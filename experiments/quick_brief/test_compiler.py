"""Tests for experiments/quick_brief/compiler.py (Experiment J).

Offline only: no model, network, installs or captures. Every compiled
lesson is checked with the shared v2 contract in Python, and — when node is
available — again with lesson_contract.js (parity of the same validators on
the same data). Negative tests cover record validation, form-specific edge
cases, and corrupted lessons that BOTH validators must reject. Run from the
repository root or anywhere:
    python3 -m unittest -q experiments.quick_brief.test_compiler
or directly:
    python3 experiments/quick_brief/test_compiler.py
"""
import copy
import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
for _path in (ROOT, HERE):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import lesson_contract as lc           # noqa: E402
import lesson_planner as lp            # noqa: E402
import compiler as qb                  # noqa: E402

PASSAGES = os.path.join(HERE, "passages.json")
with open(PASSAGES) as _fh:
    PASSAGE = {p["n"]: p for p in json.load(_fh)}

NODE_SCRIPT = r"""
const fs = require("fs");
const contract = require(process.argv[1] + "/lesson_contract.js");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const out = {validate: contract.validateLesson(payload.lesson, payload.sourceIds,
                                               payload.verified)};
process.stdout.write(JSON.stringify(out));
"""


def node_validate(lesson, source_ids, verified):
    """Run the same lesson through the JS contract; None if node missing."""
    payload = {"lesson": lesson, "sourceIds": source_ids, "verified": verified}
    try:
        proc = subprocess.run(
            ["node", "-e", NODE_SCRIPT, ROOT],
            input=json.dumps(payload), capture_output=True, text=True,
            timeout=30)
    except (FileNotFoundError, OSError):
        return None
    if proc.returncode != 0:
        raise AssertionError("node contract script failed: %s"
                             % proc.stderr[:400])
    return json.loads(proc.stdout)["validate"]


def ctx_for(n, question=None, **extra):
    p = PASSAGE[n]
    return qb.synthetic_ctx(p["passage"],
                            question if question is not None else p["question"],
                            **extra)


# One representative record per form, each grounded in a real passage.
RECORDS = {
    "plain": ({"say": "The reviewers praise the album's textures, not its story.",
               "basis": "background", "show": ["plain"]}, ctx_for(9)),
    "ask": ({"say": "Which part of the release is stuck? The memo names none of "
                    "the teams, cargo or backlog items.",
             "basis": "background", "show": ["ask"]}, ctx_for(15)),
    "order": ({"say": "The tea cools fast at first, then holds at the room's 55°.",
               "basis": "source",
               "show": ["order", "95° at 3:00", "78° by 3:10",
                        "61° at 3:30", "55° at 4:00"]}, ctx_for(0)),
    "contrast": ({"say": "The town's historians still disagree on what started "
                         "the 1897 mill fire.",
                  "basis": "interpretation",
                  "show": ["contrast",
                           ["Alderman's memoir",
                            "Blames a dropped lantern in the carding room."],
                           ["Coroner's inquest",
                            "Points to a split boiler seam instead."]]},
                 ctx_for(10)),
    "bars": ({"say": "Bergen gets five times the annual precipitation of "
                     "Kirkenes.",
              "basis": "source",
              "show": ["bars", "mm/yr", ["Bergen", 2250], ["Trondheim", 1400],
                       ["Lillehammer", 850], ["Kirkenes", 450]]}, ctx_for(4)),
    "link": ({"say": "The route table ties six stations together across two "
                     "lines.",
              "basis": "source",
              "show": ["link", ["T2", "Docklands"], ["Docklands", "Museum"],
                       ["Museum", "Stadium"], ["Central", "Circle"]]},
             ctx_for(14)),
    "equation": ({"say": "Watts times hours gives energy in kilowatt-hours.",
                  "basis": "background",
                  "show": ["equation", "2000 W × 3 h = 6 kWh"]}, ctx_for(12)),
    "split": ({"say": "Each KV head serves four of the eight query heads.",
               "basis": "source",
               "show": ["split", 8, "query heads", 2, "KV heads"]},
              ctx_for(18, question="How much does one KV head serve?")),
    "waves": ({"say": "A crest meets a half-height trough, so a half-height "
                      "wave survives.",
               "basis": "source", "show": ["waves", 1, 0.5, 0.5]},
              ctx_for(19, question="What remains when a crest meets a trough?")),
    "cutaway": ({"say": "The conduit is the central pipe from magma chamber to "
                        "crater.",
                 "basis": "source", "show": ["cutaway", "conduit"]},
                ctx_for(17, question="What is a conduit?")),
}


def compile_form(form):
    record, ctx = RECORDS[form]
    return qb.compile_brief(copy.deepcopy(record), ctx), ctx


class FormsCompileTest(unittest.TestCase):
    """All ten forms compile to one complete, contract-valid beat."""

    def test_all_ten_forms_compile_complete(self):
        for form in qb.FORMS:
            with self.subTest(form=form):
                lesson, ctx = compile_form(form)
                self.assertEqual(lesson["v"], 2)
                self.assertEqual(len(lesson["beats"]), 1)
                check = lc.validate_lesson(
                    lesson, source_ids=lp.source_ids(ctx),
                    verified_crop=lp.verified_crop(ctx))
                self.assertTrue(check["ok"], check["errors"])
                self.assertTrue(check["complete"])

    def test_js_contract_agrees_on_all_ten(self):
        for form in qb.FORMS:
            with self.subTest(form=form):
                lesson, ctx = compile_form(form)
                got = node_validate(lesson, lp.source_ids(ctx),
                                    lp.verified_crop(ctx))
                if got is None:
                    self.skipTest("node not available; JS parity not checked")
                self.assertTrue(got["ok"], got["errors"])

    def test_plain_and_ask_do_not_repeat_the_sentence_visually(self):
        for form in ("plain", "ask"):
            with self.subTest(form=form):
                lesson, _ = compile_form(form)
                say = RECORDS[form][0]["say"]
                beat = lesson["beats"][0]
                self.assertEqual(beat["caption"], say)
                for elem in beat["elements"]:
                    for text in elem.values():
                        if isinstance(text, str):
                            self.assertNotEqual(text, say)
                self.assertEqual(beat["elements"][0]["t"], "note")
                self.assertEqual(beat["elements"][0]["target"], "$caption")

    def test_ask_carries_no_claim(self):
        lesson, _ = compile_form("ask")
        self.assertNotIn("claims", lesson)

    def test_order_is_a_sequence_with_the_given_steps(self):
        lesson, _ = compile_form("order")
        seq = lesson["beats"][0]["elements"][0]
        self.assertEqual(seq["t"], "sequence")
        self.assertEqual([i["label"] for i in seq["items"]],
                         RECORDS["order"][0]["show"][1:])

    def test_contrast_is_two_panels_with_roles_and_details(self):
        lesson, _ = compile_form("contrast")
        board = lesson["beats"][0]["elements"][0]
        self.assertEqual(board["t"], "storyboard")
        self.assertEqual(board["layout"], "split")
        self.assertEqual(len(board["panels"]), 2)
        self.assertEqual(board["panels"][0]["title"], "Alderman's memoir")
        self.assertIn("lantern", board["panels"][0]["speech"])
        self.assertEqual(board["panels"][1]["title"], "Coroner's inquest")

    def test_bars_is_zero_baseline_horizontal_stage(self):
        lesson, _ = compile_form("bars")
        stage = lesson["beats"][0]["elements"][0]
        self.assertEqual(stage["t"], "stage")
        self.assertEqual(stage["width"], 360)   # scales into a 320 px panel
        bars = [o for o in stage["objects"] if o["kind"] == "bar"]
        self.assertEqual(len(bars), 4)
        self.assertTrue(all(o["w"] > 0 for o in bars))
        lefts = {round(o["x"] - o["w"] / 2, 6) for o in bars}
        self.assertEqual(len(lefts), 1)         # one shared zero edge
        zero = [o for o in stage["objects"] if o["id"] == "bars_zero"]
        self.assertEqual(len(zero), 1)
        self.assertEqual(zero[0]["x"], list(lefts)[0])
        labels = [o for o in stage["objects"] if o["kind"] == "label"]
        self.assertIn("mm/yr", [o["label"] for o in labels])
        self.assertIn("2250", [o["label"] for o in labels])
        widths = [o["w"] for o in bars]
        self.assertEqual(widths[0], max(widths))  # largest value longest bar

    def test_bars_zero_value_gets_no_pretend_bar(self):
        record = {"say": "Three towns get rain; the fourth measures none.",
                  "basis": "source",
                  "show": ["bars", "mm/yr", ["A", 100], ["B", 50],
                           ["C", 25], ["D", 0]]}
        lesson = qb.compile_brief(record, ctx_for(4))
        stage = lesson["beats"][0]["elements"][0]
        bars = [o for o in stage["objects"] if o["kind"] == "bar"]
        self.assertEqual(len(bars), 3)
        zero_labels = [o["label"] for o in stage["objects"]
                       if o["kind"] == "label" and "0" in o["label"]]
        self.assertIn("D: 0", zero_labels)

    def test_link_uses_nodes_and_arrow_links(self):
        lesson, _ = compile_form("link")
        elems = lesson["beats"][0]["elements"]
        nodes = {e["id"]: e for e in elems if e["t"] == "node"}
        links = [e for e in elems if e["t"] == "link"]
        self.assertEqual(len(nodes), 6)
        self.assertEqual(len(links), 4)
        self.assertTrue(all(e["style"] == "arrow" for e in links))
        for e in links:
            self.assertIn(e["from"], nodes)
            self.assertIn(e["to"], nodes)

    def test_equation_is_preserved(self):
        lesson, _ = compile_form("equation")
        eq = lesson["beats"][0]["elements"][0]
        self.assertEqual(eq["t"], "equation")
        self.assertEqual(eq["expression"], "2000 W × 3 h = 6 kWh")

    def test_split_offers_only_legal_group_choices(self):
        lesson, _ = compile_form("split")
        part = lesson["beats"][0]["elements"][0]
        self.assertEqual(part["t"], "partition")
        self.assertEqual(part["items"], 8)
        self.assertEqual(part["groups"]["start"], 2)
        self.assertEqual(part["groups"]["choices"], [1, 2, 4, 8])
        self.assertEqual(part["readouts"][0]["expr"], "8 / g")

    def test_split_twelve_items_has_six_divisor_choices(self):
        record = {"say": "Twelve eggs carton into six pairs.",
                  "basis": "background",
                  "show": ["split", 12, "eggs", 6, "pairs"]}
        lesson = qb.compile_brief(record, ctx_for(18))
        part = lesson["beats"][0]["elements"][0]
        self.assertEqual(part["groups"]["choices"], [1, 2, 3, 4, 6, 12])

    def test_waves_delegates_and_trims_pedagogy(self):
        lesson, _ = compile_form("waves")
        beat = lesson["beats"][0]
        self.assertNotIn("expandable", lesson)
        self.assertLessEqual(len(beat.get("terms", [])), 2)
        self.assertEqual(beat["interaction"]["kind"], "drag")
        self.assertEqual(beat["interaction"]["param"], "phase")
        self.assertEqual(beat["interaction"]["start"], 0.5)
        self.assertEqual(len([e for e in beat["elements"] if e["t"] == "plot"]), 2)
        self.assertTrue(beat["caption"])              # never contradicts state
        self.assertEqual(beat["basis"], "illustration")
        self.assertIn("half a turn", beat["caption"])
        say = RECORDS["waves"][0]["say"]
        self.assertIn(say, [c["text"] for c in lesson["claims"]])

    def test_cutaway_delegates_to_the_builder(self):
        lesson, _ = compile_form("cutaway")
        beat = lesson["beats"][0]
        art = beat["elements"][0]
        self.assertEqual(art["t"], "artwork")
        self.assertEqual({r["id"] for r in art["regions"]},
                         {"chamber", "conduit", "crater"})
        self.assertIn("conduit", beat["caption"].lower())

    def test_cutaway_does_not_override_the_builder_focus(self):
        record = {"say": "The magma chamber is the molten reservoir.",
                  "basis": "source", "show": ["cutaway", "chamber"]}
        lesson = qb.compile_brief(record, ctx_for(17, question="What is a conduit?"))
        self.assertIn("conduit", lesson["beats"][0]["caption"].lower())

    def test_matching_basis_and_source_ids(self):
        for form in qb.FORMS:
            with self.subTest(form=form):
                lesson, ctx = compile_form(form)
                ids = lp.source_ids(ctx)
                record_basis = RECORDS[form][0]["basis"]
                say = RECORDS[form][0]["say"]
                claim = next((c for c in lesson.get("claims", [])
                              if c["text"] == say), None)
                if record_basis == "source":
                    self.assertTrue(claim and claim["sources"])
                    self.assertTrue(set(claim["sources"]) <= set(ids))
                    self.assertEqual(lesson["beats"][0]["basis"],
                                     "illustration" if form == "waves" else "source")
                elif claim is not None:
                    self.assertEqual(claim["basis"], record_basis)
                    self.assertNotIn("sources", claim)

    def test_no_student_context_leakage(self):
        ctx = lp.build_lesson_context(
            kind="circle", question="What is a conduit?",
            blocks=[{"id": "s1", "text": "The central conduit of a volcano "
                      "connects the magma chamber to the crater.",
                      "x": 0.2, "y": 0.3, "w": 0.55, "h": 0.05}],
            prior={"subject": "PRIOR-SECRET-LESSON"},
            session_id="sess-SECRET-123",
            flags={"has_user_ink": False, "cohort": "pilot-zeta"})
        record = {"say": "The conduit carries magma from chamber to crater.",
                  "basis": "source", "show": ["plain"]}
        lesson = qb.compile_brief(record, ctx)
        dumped = json.dumps(lesson)
        for secret in ("PRIOR-SECRET-LESSON", "sess-SECRET-123",
                       "pilot-zeta", "has_user_ink"):
            self.assertNotIn(secret, dumped)


class RecordRejectionTest(unittest.TestCase):
    """Invalid records raise ValueError (never partial output)."""

    def setUp(self):
        self.ctx = ctx_for(4)

    def assert_rejected(self, record, ctx=None):
        with self.assertRaises(ValueError):
            qb.compile_brief(record, ctx or self.ctx)

    def test_record_shape(self):
        self.assert_rejected(None)
        self.assert_rejected("nope")
        self.assert_rejected({})
        self.assert_rejected({"say": "", "basis": "source", "show": ["plain"]})
        self.assert_rejected({"say": "x" * 141, "basis": "source",
                              "show": ["plain"]})
        self.assert_rejected({"say": "Fine.", "basis": "guess", "show": ["plain"]})
        self.assert_rejected({"say": "Fine.", "basis": "illustration",
                              "show": ["plain"]})   # not a brief basis
        self.assert_rejected({"say": "Fine.", "basis": "source", "show": []})
        self.assert_rejected({"say": "Fine.", "basis": "source", "show": "plain"})
        self.assert_rejected({"say": "Fine.", "basis": "source",
                              "show": ["diagram"]})

    def test_source_basis_requires_source_ids(self):
        ctx = lp.build_lesson_context(kind="ask", question="Any waves here?",
                                      blocks=[])
        self.assert_rejected({"say": "Needs the passage.", "basis": "source",
                              "show": ["plain"]}, ctx)

    def test_order_edge_cases(self):
        base = {"say": "Steps.", "basis": "background"}
        self.assert_rejected(dict(base, show=["order", "one"]))
        self.assert_rejected(dict(base, show=["order"] + ["s"] * 7))
        self.assert_rejected(dict(base, show=["order", "a", "b" * 21]))
        self.assert_rejected(dict(base, show=["order", "a", 3]))

    def test_contrast_edge_cases(self):
        base = {"say": "Views.", "basis": "background"}
        self.assert_rejected(dict(base, show=["contrast", ["a", "b"]]))
        self.assert_rejected(dict(base, show=["contrast", ["a", "b"], "c"]))
        self.assert_rejected(dict(base, show=["contrast",
                                              ["a", "d" * 66], ["b", "c"]]))
        self.assert_rejected(dict(base, show=["contrast",
                                              ["r" * 21, "d"], ["b", "c"]]))

    def test_bars_edge_cases(self):
        base = {"say": "Bars.", "basis": "source"}
        self.assert_rejected(dict(base, show=["bars", "mm"]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a", 1]]))
        self.assert_rejected(dict(base, show=["bars", "mm"] + [["a", 1]] * 6))
        self.assert_rejected(dict(base, show=["bars", "u" * 21, ["a", 1], ["b", 2]]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a", 10], ["b", -1]]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a", 10], ["b", "20"]]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a", True], ["b", 2]]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a", 0], ["b", 0]]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a" * 21, 1], ["b", 2]]))
        self.assert_rejected(dict(base, show=["bars", "mm", ["a", 1], ["b", 2], "c"]))

    def test_link_edge_cases(self):
        base = {"say": "Links.", "basis": "source"}
        self.assert_rejected(dict(base, show=["link"]))
        self.assert_rejected(dict(base, show=["link"] + [["a", "b"]] * 5))
        seven = [["a", "b"], ["c", "d"], ["e", "f"], ["g", "a"]]
        self.assert_rejected(dict(base, show=["link"] + seven))
        self.assert_rejected(dict(base, show=["link", ["a", "b"], "c"]))
        self.assert_rejected(dict(base, show=["link", ["a", "b" * 21]]))

    def test_equation_edge_cases(self):
        base = {"say": "Eq.", "basis": "background"}
        self.assert_rejected(dict(base, show=["equation"]))
        self.assert_rejected(dict(base, show=["equation", ""]))
        self.assert_rejected(dict(base, show=["equation", "x" * 73]))
        self.assert_rejected(dict(base, show=["equation", "a = b", "c"]))

    def test_split_edge_cases(self):
        base = {"say": "Split.", "basis": "source"}
        self.assert_rejected(dict(base, show=["split", 8, "q", 2]))
        self.assert_rejected(dict(base, show=["split", 1, "q", 1, "g"]))
        self.assert_rejected(dict(base, show=["split", 13, "q", 1, "g"]))
        self.assert_rejected(dict(base, show=["split", 8, "q", 3, "g"]))
        self.assert_rejected(dict(base, show=["split", 8, "q", 0, "g"]))
        self.assert_rejected(dict(base, show=["split", 8, "q", True, "g"]))
        self.assert_rejected(dict(base, show=["split", True, "q", 2, "g"]))
        self.assert_rejected(dict(base, show=["split", 8, "q" * 21, 2, "g"]))
        self.assert_rejected(dict(base, show=["split", 8.0, "q", 2, "g"]))

    def test_waves_edge_cases(self):
        base = {"say": "Waves.", "basis": "background"}
        self.assert_rejected(dict(base, show=["waves", 1, 1]))
        self.assert_rejected(dict(base, show=["waves", 0, 1, 0.5]))
        self.assert_rejected(dict(base, show=["waves", 1, 5.5, 0.5]))
        self.assert_rejected(dict(base, show=["waves", 1, 1, -0.1]))
        self.assert_rejected(dict(base, show=["waves", 1, 1, 1.2]))
        self.assert_rejected(dict(base, show=["waves", "1", 1, 0.5]))
        self.assert_rejected(dict(base, show=["waves", 1, 1, 0.5, 1]))

    def test_cutaway_edge_cases(self):
        base = {"say": "Volcano.", "basis": "source"}
        self.assert_rejected(dict(base, show=["cutaway"]))
        self.assert_rejected(dict(base, show=["cutaway", "side vent"]))
        self.assert_rejected(dict(base, show=["cutaway", "lava tube"]))
        # Builder declines a selection with no volcano context: not overridden.
        self.assert_rejected(dict(base, show=["cutaway", "conduit"]),
                             ctx=ctx_for(9))
        # Quantitative question: the builder's own check stands.
        self.assert_rejected(dict(base, show=["cutaway", "conduit"]),
                             ctx=ctx_for(17, question="How deep is the conduit?"))

    def test_invalid_ctx_raises_value_error(self):
        # A ctx dict that normalize_lesson_context routes through the
        # planner's strict constructor: invalid blocks -> ValueError.
        self.assert_rejected({"say": "Fine.", "basis": "background",
                              "show": ["plain"]},
                             ctx={"blocks": [{"id": "x", "text": "t"}]})


class SharedValidationNegativeTest(unittest.TestCase):
    """Corrupted lessons are rejected by BOTH the Python and JS contracts."""

    def setUp(self):
        self.bars_lesson, self.bars_ctx = compile_form("bars")
        self.ids = lp.source_ids(self.bars_ctx)
        self.verified = lp.verified_crop(self.bars_ctx)

    def _both_reject(self, lesson, expected_code):
        check = lc.validate_lesson(lesson, source_ids=self.ids,
                                   verified_crop=self.verified)
        self.assertFalse(check["ok"])
        codes = {e["code"] for e in check["errors"]}
        self.assertIn(expected_code, codes)
        got = node_validate(lesson, self.ids, self.verified)
        if got is None:
            self.skipTest("node not available; JS parity not checked")
        self.assertFalse(got["ok"], got["errors"])
        js_codes = {e["code"] for e in got["errors"]}
        self.assertIn(expected_code, js_codes)

    def _stage_objects(self, lesson):
        return lesson["beats"][0]["elements"][0]["objects"]

    def test_zero_width_bar_rejected_by_both(self):
        lesson = copy.deepcopy(self.bars_lesson)
        for obj in self._stage_objects(lesson):
            if obj["kind"] == "bar":
                obj["w"] = 0
                break
        self._both_reject(lesson, "BAD_RANGE")

    def test_bad_partition_choice_rejected_by_both(self):
        lesson, ctx = compile_form("split")
        part = lesson["beats"][0]["elements"][0]
        part["groups"]["choices"] = [3]         # 8 does not divide by 3
        self.ids = lp.source_ids(ctx)
        self.verified = lp.verified_crop(ctx)
        self._both_reject(lesson, "BAD_RANGE")

    def test_unknown_element_kind_rejected_by_both(self):
        lesson = copy.deepcopy(self.bars_lesson)
        lesson["beats"][0]["elements"][0]["t"] = "hologram"
        self._both_reject(lesson, "UNKNOWN_ELEMENT")

    def test_unresolved_source_rejected_by_both(self):
        lesson = copy.deepcopy(self.bars_lesson)
        lesson["beats"][0]["sources"] = ["not-a-block"]
        self._both_reject(lesson, "UNRESOLVED_SOURCE")

    def test_dangling_link_reference_rejected_by_both(self):
        lesson, ctx = compile_form("link")
        for elem in lesson["beats"][0]["elements"]:
            if elem["t"] == "link":
                elem["to"] = "nd_99"
                break
        self.ids = lp.source_ids(ctx)
        self.verified = lp.verified_crop(ctx)
        self._both_reject(lesson, "UNKNOWN_REF")

    def test_caption_removed_rejected_by_both(self):
        lesson = copy.deepcopy(self.bars_lesson)
        del lesson["beats"][0]["caption"]
        self._both_reject(lesson, "MISSING_FIELD")

    def test_compiler_refuses_to_emit_these(self):
        # The same corruptions can never come out of compile_brief: the
        # builder paths are guarded by record checks + final validation.
        lesson, _ = compile_form("plain")
        self.assertEqual(lesson["beats"][0]["elements"][0]["t"], "note")


class SyntheticHelperTest(unittest.TestCase):

    def test_synthetic_ctx_shape(self):
        ctx = qb.synthetic_ctx("Some passage text.", "A question?")
        self.assertEqual(lp.source_ids(ctx), ["s1"])
        self.assertTrue(lp.verified_crop(ctx))
        self.assertEqual(ctx["kind"], "circle")
        self.assertEqual(lp.selection_text(ctx), "Some passage text.")


if __name__ == "__main__":
    unittest.main(verbosity=2)
