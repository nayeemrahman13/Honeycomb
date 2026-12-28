"""Offline unit tests for the Canvas v2 lesson planner.

No model, network, capture or API key: the streaming client is a fake that
replays fixed NDJSON chunks. Run:
    python3 -m unittest -q test_lesson_planner
"""
import json
import os
import unittest
from unittest import mock

import lesson_contract as lc
import lesson_planner as lp

BLOCKS = [
    {"id": "o1", "text": "2x + 3 = 11", "x": 0.2, "y": 0.3, "w": 0.2, "h": 0.02},
    {"id": "o2", "text": "solve for x", "x": 0.2, "y": 0.35, "w": 0.2, "h": 0.02},
]
SELECTION = {
    "crop": {"x": 0.2, "y": 0.3, "w": 0.25, "h": 0.1},
    "ocr_blocks": BLOCKS,
    "verified": True,
    "prompt": "",
}


class FakeLessonClient:
    """Duck-typed planner client: replays NDJSON text in small chunks."""

    def __init__(self, text, exc=None):
        self.text = text
        self.exc = exc
        self.calls = 0
        self.messages = None
        self.last_usage = {"prompt_tokens": 40, "completion_tokens": 90,
                           "total_tokens": 130, "model": "fake-model"}

    def stream_json(self, messages, on_delta):
        self.calls += 1
        self.messages = messages
        if self.exc is not None:
            raise self.exc
        for i in range(0, len(self.text), 7):
            on_delta(self.text[i:i + 7])
        return self.text


def circle_ctx(question=""):
    return lp.build_lesson_context(
        kind="circle", question=question, blocks=BLOCKS, selection=dict(SELECTION)
    )


def ndjson(*records):
    return "\n".join(json.dumps(r) for r in records)


class ContextTest(unittest.TestCase):
    def test_blank_circle_is_a_teach_request(self):
        """Product bar #1: an empty question on a circle must still teach."""
        ctx = circle_ctx(question="")
        payload = lp.lesson_context_for_model(ctx)
        self.assertEqual(payload["request_kind"], "circle")
        self.assertTrue(payload["flags"]["blank_circle"])
        self.assertFalse(payload["flags"]["automatic"])
        # A circle with a question is still a circle, never automatic.
        ctx_q = circle_ctx(question="why does x = 4?")
        payload_q = lp.lesson_context_for_model(ctx_q)
        self.assertFalse(payload_q["flags"]["automatic"])
        self.assertFalse(payload_q["flags"]["blank_circle"])

    def test_screen_scan_without_question_is_automatic(self):
        ctx = lp.build_lesson_context(kind="automatic", question="", blocks=BLOCKS)
        payload = lp.lesson_context_for_model(ctx)
        self.assertTrue(payload["flags"]["automatic"])

    def test_typed_screen_question_is_an_ask(self):
        ctx = lp.build_lesson_context(kind="ask", question="What is GQA?", blocks=BLOCKS)
        payload = lp.lesson_context_for_model(ctx)
        self.assertEqual(payload["request_kind"], "ask")
        self.assertFalse(payload["flags"]["automatic"])

    def test_model_payload_never_carries_geometry(self):
        ctx = circle_ctx()
        payload = lp.lesson_context_for_model(ctx)
        blob = json.dumps(payload)
        for key in ("crop", "x", "y", "w", "h", "rect", "image"):
            self.assertNotIn('"%s"' % key, blob)

    def test_depth_budgets(self):
        plain = [{"id": "o1", "text": "The poet writes about grief.", "x": 0.2, "y": 0.3, "w": 0.3, "h": 0.02}]
        simple = lp.estimate_depth(lp.build_lesson_context(
            kind="automatic", question="", blocks=plain))
        self.assertEqual(simple["depth"], "simple")
        self.assertEqual(simple["max_tokens"], 200)
        rel = lp.estimate_depth(lp.build_lesson_context(
            kind="ask", question="what is this", blocks=plain))
        self.assertEqual(rel["depth"], "relationship")
        # Product bar #1: a blank circle on one term gets the same depth as a
        # typed question about it, never the one-line summary budget.
        blank = lp.estimate_depth(lp.build_lesson_context(
            kind="circle", question="", blocks=plain,
            selection={"crop": {"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.05},
                       "ocr_blocks": plain, "verified": True}))
        self.assertEqual(blank["depth"], rel["depth"])
        sim = lp.estimate_depth(circle_ctx())  # equation present
        self.assertEqual(sim["depth"], "simulation")
        self.assertEqual(sim["max_tokens"], 1200)
        arch = lp.estimate_depth(lp.build_lesson_context(
            kind="ask", question="how does the architecture pipeline work?",
            blocks=[{"id": "o%d" % i, "text": "layer %d" % i, "x": 0.1, "y": 0.1 * i, "w": 0.2, "h": 0.01} for i in range(8)]))
        self.assertEqual(arch["depth"], "architecture")

    def test_prompt_treats_blank_circle_as_full_teach_request(self):
        self.assertIn("flags.blank_circle", lp.SYSTEM_PROMPT)
        self.assertIn("never answer that there is nothing to explain", lp.SYSTEM_PROMPT)

    def test_crop_image_attached_only_when_text_cannot_carry_the_selection(self):
        crop = "data:image/jpeg;base64,AAAA"
        sel = {"crop": {"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.05}, "ocr_blocks": [], "verified": True}
        figure = lp.build_lesson_context(kind="circle", blocks=[], selection=sel, crop_image=crop)
        msgs = lp.build_lesson_messages(figure)
        parts = msgs[1]["content"]
        self.assertIsInstance(parts, list)
        self.assertEqual(parts[1]["image_url"]["url"], crop)
        self.assertTrue(json.loads(parts[0]["text"])["flags"]["has_crop_image"])

        worded = lp.build_lesson_context(
            kind="circle", blocks=BLOCKS, selection=dict(SELECTION), crop_image=crop)
        self.assertIsInstance(lp.build_lesson_messages(worded)[1]["content"], str)

        inked = lp.build_lesson_context(
            kind="circle", blocks=BLOCKS, selection=dict(SELECTION), crop_image=crop,
            flags={"has_user_ink": True})
        self.assertIsInstance(lp.build_lesson_messages(inked)[1]["content"], list)

        screen = lp.build_lesson_context(kind="ask", question="what is this", blocks=BLOCKS,
                                         crop_image=crop)
        self.assertIsInstance(lp.build_lesson_messages(screen)[1]["content"], str)

    def test_crop_classifier_routes_pixels_for_layout_classes(self):
        crop = "data:image/jpeg;base64,AAAA"
        cls = {"label": "table", "confidence": 0.91, "pixels_probability": 0.93,
               "pixels_required": True, "probabilities": {"table": 0.91, "text": 0.02}}
        with mock.patch("crop_classifier.inference.classify_data_url", return_value=cls):
            ctx = lp.build_lesson_context(
                kind="circle", blocks=BLOCKS, selection=dict(SELECTION), crop_image=crop)
            parts = lp.build_lesson_messages(ctx)[1]["content"]
            self.assertIsInstance(parts, list)
            payload = json.loads(parts[0]["text"])
            self.assertEqual(payload["flags"]["crop_type"], "table")
            self.assertEqual(payload["flags"]["crop_type_confidence"], 0.91)

    def test_crop_classifier_withholds_pixels_for_plain_text(self):
        crop = "data:image/jpeg;base64,AAAA"
        cls = {"label": "text", "confidence": 0.88, "pixels_probability": 0.04,
               "pixels_required": False, "probabilities": {"table": 0.02, "text": 0.88}}
        with mock.patch("crop_classifier.inference.classify_data_url", return_value=cls):
            ctx = lp.build_lesson_context(
                kind="circle", blocks=BLOCKS, selection=dict(SELECTION), crop_image=crop)
            self.assertIsInstance(lp.build_lesson_messages(ctx)[1]["content"], str)
            payload = lp.lesson_context_for_model(ctx)
            self.assertEqual(payload["flags"]["crop_type"], "text")
            self.assertFalse(payload["flags"]["has_crop_image"])

    def test_crop_classifier_also_routes_quick_explain_crop(self):
        crop = "data:image/jpeg;base64,AAAA"
        cls = {"label": "chart", "confidence": 0.9, "pixels_probability": 0.91,
               "pixels_required": True, "probabilities": {"chart": 0.9, "text": 0.02}}
        chart_blocks = [
            {"id": "c1", "text": "revenue", "x": 0.2, "y": 0.3, "w": 0.2, "h": 0.02},
            {"id": "c2", "text": "2024", "x": 0.2, "y": 0.35, "w": 0.2, "h": 0.02},
        ]
        selection = dict(SELECTION, ocr_blocks=chart_blocks)
        with mock.patch("crop_classifier.inference.classify_data_url", return_value=cls):
            ctx = lp.build_lesson_context(
                kind="circle", blocks=chart_blocks, selection=selection, crop_image=crop,
                flags={"quick_explain": True})
            parts = lp.build_quick_messages(ctx)[1]["content"]
            self.assertIsInstance(parts, list)
            payload = lp.quick_context_for_model(ctx)
            self.assertEqual(payload["flags"]["crop_type"], "chart")
            self.assertTrue(payload["flags"]["has_crop_image"])
            self.assertEqual(payload["representation"]["kind"], "choice")

    def test_crop_classifier_preserves_parsed_quick_equation(self):
        crop = "data:image/jpeg;base64,AAAA"
        cls = {"label": "equation", "confidence": 0.9, "pixels_probability": 0.91,
               "pixels_required": True, "probabilities": {"equation": 0.9, "text": 0.02}}
        with mock.patch("crop_classifier.inference.classify_data_url", return_value=cls):
            ctx = lp.build_lesson_context(
                kind="circle", blocks=BLOCKS, selection=dict(SELECTION), crop_image=crop,
                flags={"quick_explain": True})
            payload = lp.quick_context_for_model(ctx)
            self.assertEqual(payload["representation"]["kind"], "equation")
            self.assertEqual(payload["parsed"]["equation"], "2x + 3 = 11")

    def test_chart_classifier_overrides_equation_like_axis_text(self):
        crop = "data:image/jpeg;base64,AAAA"
        cls = {"label": "chart", "confidence": 0.9, "pixels_probability": 0.91,
               "pixels_required": True, "probabilities": {"chart": 0.9, "text": 0.02}}
        with mock.patch("crop_classifier.inference.classify_data_url", return_value=cls):
            ctx = lp.build_lesson_context(
                kind="circle", blocks=BLOCKS, selection=dict(SELECTION), crop_image=crop,
                flags={"quick_explain": True})
            payload = lp.quick_context_for_model(ctx)
            self.assertEqual(payload["representation"]["kind"], "choice")
            self.assertNotIn("parsed", payload)

    def test_invalid_kind_rejected(self):
        with self.assertRaises(lp.LessonPlanError):
            lp.build_lesson_context(kind="poke", blocks=BLOCKS)


class EquationDetectionTest(unittest.TestCase):
    def test_detects_equation_and_ignores_prose(self):
        self.assertEqual(lp.detect_equation("2x + 3 = 11"), "2x + 3 = 11")
        self.assertIsNone(lp.detect_equation("demand equals supply in equilibrium"))
        self.assertIsNone(lp.detect_equation("see figure 3"))
        joined = lp.detect_equation("2x + 3 = 11 solve for x")
        self.assertIsNone(joined)  # trailing prose disqualifies the token
        self.assertEqual(lp.find_equation(circle_ctx()), "2x + 3 = 11")  # per-block finds it

    def test_parse_linear_equation(self):
        self.assertEqual(lp.parse_linear_equation("2x + 3 = 11"), (2.0, 3.0, 11.0, "x"))
        self.assertIsNone(lp.parse_linear_equation("a + b = c"))


class LocalLessonTest(unittest.TestCase):
    def test_local_lesson_validates_and_teaches_the_blank_circle(self):
        ctx = circle_ctx(question="")
        lesson = lp.local_lesson(ctx)
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])
        self.assertGreaterEqual(len(lesson["beats"]), 3)
        # Recognize beat quotes the source; experiment beat solves the equation.
        self.assertEqual(lesson["beats"][0]["basis"], "source")
        self.assertEqual(lesson["anchor"], "selection")
        inter_beats = [b for b in lesson["beats"] if b.get("interaction")]
        self.assertEqual(len(inter_beats), 1)
        self.assertEqual(inter_beats[0]["interaction"]["kind"], "step")

    def test_local_lesson_on_plain_text_has_no_fabricated_interaction(self):
        blocks = [{"id": "o1", "text": "The poet writes about grief.", "x": 0.2, "y": 0.3, "w": 0.3, "h": 0.02}]
        ctx = lp.build_lesson_context(kind="circle", question="", blocks=blocks,
                                      selection={"crop": {"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.05},
                                                 "ocr_blocks": blocks, "verified": True})
        lesson = lp.local_lesson(ctx)
        res = lc.validate_lesson(lesson, source_ids=["o1"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])
        self.assertFalse([b for b in lesson["beats"] if b.get("interaction")])
        # Every caption is grounded in source quotes only.
        for beat in lesson["beats"]:
            self.assertIn(beat["basis"], ("source", "illustration"))


class StreamingTest(unittest.TestCase):
    RECORDS = ndjson(
        {"subject": "Solving 2x + 3 = 11", "depth": "simulation", "anchor": "o1",
         "expandable": ["check by substitution"]},
        {"id": "b1", "caption": "Recognize: both sides weigh the same.",
         "basis": "source", "sources": ["o1"],
         "elements": [{"t": "equation", "id": "e1", "expression": "2x + 3 = 11", "highlight": ["+ 3"]}]},
        {"id": "b2", "caption": "Remove 3 from both sides.",
         "basis": "illustration",
         "elements": [{"t": "equation", "id": "e2", "expression": "2x = 8"}],
         "interaction": {"kind": "step", "id": "x1", "prompt": "Step it.",
                         "steps": [{"label": "go", "reveal": ["e2"], "highlight": ["e1"]}]}},
        {"beat": "b1", "text": "The equation appears verbatim in the selection.",
         "basis": "source", "sources": ["o1"]},
    )

    def test_stream_emits_progressive_snapshots(self):
        client = FakeLessonClient(self.RECORDS)
        ctx = circle_ctx()
        snapshots = []
        usage = {}
        lesson = lp.stream_lesson(client, ctx, snapshots.append, usage=usage)
        # Header + beat 1, then beat 2 -> at least two useful snapshots.
        self.assertGreaterEqual(len(snapshots), 2)
        first = snapshots[0]
        self.assertEqual(len(first["beats"]), 1)
        self.assertTrue(first["beats"][0]["elements"])
        last = snapshots[-1]
        self.assertEqual(len(last["beats"]), 2)
        # Final lesson is complete and claim-carrying.
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(lesson.get("_phase"), None)
        self.assertTrue(lesson.get("claims"))
        self.assertEqual(usage.get("model_requests"), 1)
        self.assertEqual(usage.get("total_tokens"), 130)
        self.assertEqual(client.messages[0]["role"], "system")
        self.assertIn("blackboard", client.messages[0]["content"])

    def test_stream_tolerates_code_fences_and_bad_lines(self):
        text = "```json\n" + self.RECORDS + "\n```\nnot json at all\n"
        client = FakeLessonClient(text)
        lesson = lp.stream_lesson(client, circle_ctx(), None)
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(len(lesson["beats"]), 2)

    def test_transport_failure_salvages_prefix_as_partial(self):
        text = self.RECORDS.splitlines()[0] + "\n" + self.RECORDS.splitlines()[1] + "\n"
        client = FakeLessonClient(text)

        def cut_midway(messages, on_delta):
            for i in range(0, len(client.text), 7):
                on_delta(client.text[i:i + 7])
            raise RuntimeError("connection reset")

        client.stream_json = cut_midway
        lesson = lp.stream_lesson(client, circle_ctx(), None)
        self.assertEqual(lesson.get("_phase"), "partial")
        clean = {k: v for k, v in lesson.items() if not k.startswith("_")}
        self.assertEqual(len(clean["beats"]), 1)
        res = lc.validate_lesson_prefix(clean, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])

    def test_empty_model_output_recovers_honestly(self):
        # No beats and no header: the pre-seeded subject still yields an
        # honest recovery lesson (an explicit request always answers).
        lesson = lp.stream_lesson(FakeLessonClient(""), circle_ctx(), None)
        clean = {k: v for k, v in lesson.items() if not k.startswith("_")}
        res = lc.validate_lesson(clean)
        self.assertTrue(res["ok"], res["errors"])
        self.assertIn("try", clean["beats"][0]["caption"].lower())

    def test_automatic_empty_screen_stays_quiet(self):
        ctx = lp.build_lesson_context(kind="automatic", question="", blocks=[])
        self.assertIsNone(lp.stream_lesson(FakeLessonClient(""), ctx, None))

    def test_explicit_empty_selection_recovers_honestly(self):
        ctx = lp.build_lesson_context(kind="circle", question="", blocks=[])
        lesson = lp.stream_lesson(FakeLessonClient(""), ctx, None)
        res = lc.validate_lesson(lesson)
        self.assertTrue(res["ok"], res["errors"])
        self.assertIn("circle", lesson["beats"][0]["caption"].lower())

    def test_malformed_beat_is_dropped_not_the_whole_lesson(self):
        bad_plot = {"t": "plot", "id": "p1", "y": {"min": 0, "max": 100},
                    "curves": [{"expr": "120 - 2*Q", "label": "demand"}]}
        text = ndjson(
            {"subject": "Price ceilings", "depth": "relationship", "anchor": "o1"},
            {"id": "b1", "caption": "Here is the equation.", "basis": "source", "sources": ["o1"],
             "elements": [{"t": "equation", "id": "e1", "expression": "2x + 3 = 11"}]},
            {"id": "b2", "caption": "A broken plot.", "basis": "illustration", "elements": [bad_plot]},
            {"id": "b3", "caption": "Remove 3 from both sides.", "basis": "illustration",
             "elements": [{"t": "equation", "id": "e2", "expression": "2x = 8"}]},
        )
        snapshots = []
        usage = {}
        lesson = lp.stream_lesson(FakeLessonClient(text), circle_ctx(), snapshots.append, usage=usage)
        self.assertEqual([b["id"] for b in lesson["beats"]], ["b1", "b3"])
        self.assertEqual(usage["dropped_beats"], 1)
        self.assertNotIn("_phase", lesson)
        self.assertEqual(lesson["subject"], "Price ceilings")
        self.assertEqual([b["id"] for b in snapshots[-1]["beats"]], ["b1", "b3"])

    def test_prompt_plot_and_drag_examples_validate(self):
        def example(marker):
            line = next(l for l in lp.SYSTEM_PROMPT.splitlines() if marker in l and l.startswith("- {"))
            return json.loads(line[2:])

        plot = example('"t":"plot"')
        drag = example('"kind":"drag"')
        drag["prompt"] = "Drag the ceiling."
        lesson = {
            "v": 2, "subject": "Prompt examples", "depth": "simulation",
            "beats": [{"id": "b1", "caption": "The market.", "basis": "illustration",
                       "elements": [plot], "interaction": drag}],
        }
        res = lc.validate_lesson(lesson, source_ids=["o1"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])

    def test_long_subject_is_clipped_at_a_word(self):
        text = "How grouped query attention shares key and value heads across many query heads to save memory"
        subject = lp._clip_subject(text)
        self.assertLessEqual(len(subject), lp.MAX_SUBJECT)
        self.assertTrue(text.startswith(subject + " "), subject)

    def test_nonstreaming_dict_response(self):
        payload = {
            "v": 2, "subject": "Dict lesson", "depth": "simple",
            "beats": [{"id": "b1", "caption": "One beat.", "basis": "source",
                       "elements": [{"t": "text", "id": "w1", "text": "hi"}]}],
        }
        client = FakeLessonClient("")
        client.stream_json = lambda messages, on_delta: payload
        lesson = lp.stream_lesson(client, circle_ctx(), None)
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])


class RelationshipFirstTest(unittest.TestCase):
    """Experiment switch HONEYCOMB_RELATIONSHIP_FIRST (LENS_DIAGRAM_PLAN §2.3):
    the first streamed record is the complete relationship. OFF must keep
    today's behavior byte-for-byte."""

    SWITCH = {"HONEYCOMB_RELATIONSHIP_FIRST": "1"}

    # GQA-style stream in the ON ordering: relationship beat first, header
    # second, prose later. The first record carries evidence, one visual
    # relationship (nodes + link) and a complete value interaction.
    GQA_RECORDS = ndjson(
        {"id": "b1", "caption": "Eight query heads share two key/value heads.",
         "basis": "source", "sources": ["o1"],
         "elements": [
             {"t": "node", "id": "n1", "label": "8 query heads", "shape": "box"},
             {"t": "node", "id": "n2", "label": "2 KV heads", "shape": "box"},
             {"t": "link", "from": "n1", "to": "n2", "style": "solid", "label": "share",
              "when": "kv <= 2"},
         ],
         "interaction": {"kind": "value", "id": "x1", "prompt": "Change the KV heads.",
                         "param": "kv",
                         "options": [{"value": 2, "label": "2 KV heads"},
                                     {"value": 8, "label": "8 KV heads"},
                                     {"value": 1, "label": "1 KV head"}],
                         "readouts": [{"label": "cache", "expr": "kv * 128"}]}},
        {"subject": "Grouped query attention", "depth": "relationship", "anchor": "o1",
         "expandable": ["multi-query attention", "KV cache size"]},
        {"id": "b2", "caption": "One shared stack per group of four queries.",
         "basis": "interpretation", "sources": ["o1"],
         "elements": [{"t": "note", "target": "n2", "text": "one stack per KV head", "style": "badge"}]},
    )

    # An interaction too expensive to describe up front: the first record is a
    # correct FIXED relationship (concrete numbers, no parameters); the next
    # record binds the drag control to the same demand/supply relationship.
    ECON_RECORDS = ndjson(
        {"id": "b1", "caption": "At a $60 ceiling buyers want 40, sellers supply 20: a 20-unit shortage.",
         "basis": "source", "sources": ["o1"],
         "elements": [{
             "t": "plot", "id": "p1",
             "x": {"min": 0, "max": 60, "label": "quantity"},
             "y": {"min": 0, "max": 160, "label": "price"},
             "curves": [{"expr": "140 - 2*x", "label": "demand"},
                        {"expr": "20 + 2*x", "label": "supply"}],
             "hlines": [{"at": "60", "label": "ceiling"}],
             "points": [{"x": "40", "y": "60", "label": "wanted"},
                        {"x": "20", "y": "60", "label": "supplied"}],
         }]},
        {"id": "b2", "caption": "Example: drag the ceiling itself — the gap closes at $80.",
         "basis": "illustration",
         "elements": [{
             "t": "plot", "id": "p2",
             "x": {"min": 0, "max": 60, "label": "quantity"},
             "y": {"min": 0, "max": 160, "label": "price"},
             "curves": [{"expr": "140 - 2*x", "label": "demand"},
                        {"expr": "20 + 2*x", "label": "supply"}],
             "hlines": [{"at": "P", "label": "ceiling"}],
         }],
         "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag the ceiling price.",
                         "param": "P", "min": 0, "max": 160, "step": 5, "start": 60,
                         "readouts": [{"label": "shortage",
                                       "expr": "max((140 - P) / 2 - (P - 20) / 2, 0)"}]}},
        {"subject": "Price ceilings", "depth": "simulation", "anchor": "o1",
         "expandable": ["deadweight loss"]},
    )

    # Old-style misbehavior under ON: header first, then a text-only heading
    # beat, and only the third record draws a relationship.
    MISBEHAVE_RECORDS = ndjson(
        {"subject": "Solving 2x + 3 = 11", "depth": "simulation", "anchor": "o1",
         "expandable": ["check by substitution"]},
        {"id": "b1", "caption": "Recognize: both sides weigh the same.",
         "basis": "source", "sources": ["o1"],
         "elements": [{"t": "text", "id": "w1", "text": "2x + 3 = 11", "style": "ink", "mark": "underline"}]},
        {"id": "b2", "caption": "Two sides, held equal by the equals sign.",
         "basis": "source", "sources": ["o1"],
         "elements": [{"t": "node", "id": "n1", "label": "left side"},
                      {"t": "node", "id": "n2", "label": "right side"},
                      {"t": "link", "from": "n1", "to": "n2", "style": "solid"}]},
    )

    def _stream(self, text, snapshots, usage=None):
        client = FakeLessonClient(text)
        return lp.stream_lesson(client, circle_ctx(), snapshots.append, usage=usage)

    def test_switch_off_keeps_todays_prompt_and_stream_byte_for_byte(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("HONEYCOMB_RELATIONSHIP_FIRST", None)
            self.assertFalse(lp.relationship_first_enabled())
            self.assertEqual(lp.lesson_system_prompt(), lp.SYSTEM_PROMPT)
            messages = lp.build_lesson_messages(circle_ctx())
            self.assertEqual(messages[0]["content"], lp.SYSTEM_PROMPT)
            # Today's stream: the text-only preview beat IS emitted first.
            snapshots = []
            self._stream(self.MISBEHAVE_RECORDS, snapshots)
            self.assertEqual(snapshots[0]["beats"][0]["id"], "b1")
            self.assertEqual(len(snapshots[-1]["beats"]), 2)

    def test_switch_on_rewrites_only_the_record_ordering_rules(self):
        with mock.patch.dict(os.environ, self.SWITCH):
            self.assertTrue(lp.relationship_first_enabled())
            prompt = lp.lesson_system_prompt()
            self.assertIn("First line, the COMPLETE RELATIONSHIP", prompt)
            self.assertNotIn("First line, the lesson header", prompt)
            self.assertNotIn("The preview beat needs no interaction", prompt)
            # Teaching rules stay intact.
            self.assertIn("flags.blank_circle", prompt)
            self.assertIn("never answer that there is nothing to explain", prompt)
            messages = lp.build_lesson_messages(circle_ctx())
            self.assertEqual(messages[0]["content"], prompt)

    def test_on_first_record_carries_relationship_and_complete_params(self):
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            usage = {}
            lesson = self._stream(self.GQA_RECORDS, snapshots, usage)
            # The first snapshot is exactly the first record: evidence, one
            # visual relationship and the complete interaction.
            first = snapshots[0]
            self.assertEqual([b["id"] for b in first["beats"]], ["b1"])
            kinds = {e["t"] for e in first["beats"][0]["elements"]}
            self.assertIn("link", kinds)
            inter = first["beats"][0]["interaction"]
            self.assertEqual(inter["param"], "kv")
            self.assertTrue(all(isinstance(o["value"], (int, float)) for o in inter["options"]))
            self.assertTrue(first["beats"][0]["sources"])
            # The header (subject, topics) arrives later and still lands.
            self.assertEqual(lesson["subject"], "Grouped query attention")
            self.assertEqual(lesson["expandable"], ["multi-query attention", "KV cache size"])
            self.assertEqual([b["id"] for b in lesson["beats"]], ["b1", "b2"])
            res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
            self.assertTrue(res["ok"], res["errors"])

    def test_on_expensive_interaction_fixed_relationship_first_control_next(self):
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            lesson = self._stream(self.ECON_RECORDS, snapshots)
            # First paint: the correct fixed relationship, no control yet.
            first = snapshots[0]
            self.assertEqual([b["id"] for b in first["beats"]], ["b1"])
            self.assertEqual(first["beats"][0]["elements"][0]["t"], "plot")
            self.assertNotIn("interaction", first["beats"][0])
            # The next validated record binds the drag to the same curves.
            self.assertEqual(len(snapshots[-1]["beats"]), 2)
            second = snapshots[-1]["beats"][1]
            drag = second["interaction"]
            self.assertEqual(drag["kind"], "drag")
            self.assertEqual(drag["param"], "P")
            self.assertLess(drag["min"], drag["max"])
            self.assertGreater(drag["step"], 0)
            self.assertLessEqual(drag["min"], drag["start"], drag["max"])
            # Readout evaluates at the legal initial value (60 -> shortage 20).
            ast = lc.compile_expr(drag["readouts"][0]["expr"], {"P"})["ast"]
            self.assertAlmostEqual(lc.eval_expr(ast, {"P": drag["start"]}), 20.0)
            # Final lesson opens on the fixed relationship.
            self.assertEqual(lesson["beats"][0]["id"], "b1")
            res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
            self.assertTrue(res["ok"], res["errors"])

    def test_on_holds_heading_first_and_opens_on_the_relationship(self):
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            usage = {}
            lesson = self._stream(self.MISBEHAVE_RECORDS, snapshots, usage)
            # No snapshot while the only beat is a heading; the lesson opens
            # on the first complete relationship instead.
            self.assertEqual([s["beats"][0]["id"] for s in snapshots], ["b2"])
            self.assertEqual([b["id"] for b in lesson["beats"]], ["b2"])
            self.assertEqual(usage.get("dropped_beats"), 1)
            res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
            self.assertTrue(res["ok"], res["errors"])

    def test_on_drops_first_record_with_illegal_drag_start(self):
        text = ndjson(
            {"subject": "Price ceilings", "depth": "simulation", "anchor": "o1"},
            {"id": "b1", "caption": "A ceiling you can drag.", "basis": "illustration",
             "elements": [{"t": "node", "id": "n1", "label": "demand"},
                          {"t": "node", "id": "n2", "label": "supply"},
                          {"t": "link", "from": "n1", "to": "n2", "style": "solid"}],
             "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag the ceiling.",
                             "param": "P", "min": 0, "max": 160, "step": 5, "start": 200}},
            {"id": "b2", "caption": "Example: the same control, opened where it is legal.",
             "basis": "illustration", "sources": ["o1"],
             "elements": [{"t": "node", "id": "n3", "label": "demand"},
                          {"t": "node", "id": "n4", "label": "supply"},
                          {"t": "link", "from": "n3", "to": "n4", "style": "solid", "when": "Q >= 0"}],
             "interaction": {"kind": "drag", "id": "x2", "prompt": "Drag the ceiling.",
                             "param": "Q", "min": 0, "max": 160, "step": 5, "start": 60,
                             "readouts": [{"label": "shortage",
                                           "expr": "max((140 - Q) / 2 - (Q - 20) / 2, 0)"}]}},
        )
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            usage = {}
            lesson = self._stream(text, snapshots, usage)
            self.assertEqual([s["beats"][0]["id"] for s in snapshots], ["b2"])
            self.assertEqual([b["id"] for b in lesson["beats"]], ["b2"])
            self.assertEqual(usage.get("dropped_beats"), 1)
            res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
            self.assertTrue(res["ok"], res["errors"])

    def test_on_holds_readout_that_cannot_evaluate_at_the_initial_value(self):
        text = ndjson(
            {"id": "b1", "caption": "A ceiling whose readout breaks where it opens.",
             "basis": "illustration",
             "elements": [{"t": "node", "id": "n1", "label": "demand"},
                          {"t": "node", "id": "n2", "label": "supply"},
                          {"t": "link", "from": "n1", "to": "n2", "style": "solid"}],
             "interaction": {"kind": "drag", "id": "x1", "prompt": "Drag the ceiling.",
                             "param": "P", "min": 0, "max": 160, "step": 5, "start": 60,
                             "readouts": [{"label": "gap", "expr": "10 / (P - 60)"}]}},
            {"id": "b2", "caption": "Example: the same relationship with a sound readout.",
             "basis": "illustration", "sources": ["o1"],
             "elements": [{"t": "node", "id": "n3", "label": "demand"},
                          {"t": "node", "id": "n4", "label": "supply"},
                          {"t": "link", "from": "n3", "to": "n4", "style": "solid", "when": "P >= 0"}],
             "interaction": {"kind": "drag", "id": "x2", "prompt": "Drag the ceiling.",
                             "param": "P", "min": 0, "max": 160, "step": 5, "start": 60,
                             "readouts": [{"label": "gap", "expr": "abs(P - 60)"}]}},
        )
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            lesson = self._stream(text, snapshots)
            # The contract accepts both records; only the initial-value check
            # holds the first one (10 / 0 at start).
            self.assertEqual([s["beats"][0]["id"] for s in snapshots], ["b2"])
            self.assertEqual([b["id"] for b in lesson["beats"]], ["b2"])
            res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
            self.assertTrue(res["ok"], res["errors"])

    def test_beat_is_complete_relationship_classifications(self):
        def beat(elements, interaction=None, **extra):
            out = {"id": "b1", "caption": "c", "basis": "source", "sources": ["o1"],
                   "elements": elements}
            out.update(extra)
            if interaction:
                out["interaction"] = interaction
            return out

        link = [{"t": "node", "id": "n1", "label": "a"},
                {"t": "node", "id": "n2", "label": "b"},
                {"t": "link", "from": "n1", "to": "n2", "style": "solid"}]
        link_bound = [
            {"t": "node", "id": "n1", "label": "a"},
            {"t": "node", "id": "n2", "label": "b"},
            {"t": "link", "from": "n1", "to": "n2", "style": "solid", "when": "P >= 0"},
        ]
        drag = {"kind": "drag", "id": "x1", "prompt": "p", "param": "P",
                "min": 0, "max": 160, "step": 5, "start": 60}
        # No credit: heading, lone box, prose-only, equation-only.
        self.assertFalse(lp.beat_is_complete_relationship(
            beat([{"t": "text", "id": "w1", "text": "heading"}])))
        self.assertFalse(lp.beat_is_complete_relationship(
            beat([{"t": "node", "id": "n1", "label": "lone box"}])))
        self.assertFalse(lp.beat_is_complete_relationship(
            beat([{"t": "note", "target": "n1", "text": "note", "style": "margin"}])))
        self.assertFalse(lp.beat_is_complete_relationship(
            beat([{"t": "equation", "id": "e1", "expression": "2x + 3 = 11"}])))
        # No credit: a link whose endpoints are not in the beat.
        self.assertFalse(lp.beat_is_complete_relationship(beat(
            [{"t": "link", "from": "n1", "to": "n2", "style": "solid"}])))
        # Credit: a drawn relationship, with or without a legal bound control.
        self.assertTrue(lp.beat_is_complete_relationship(beat(link)))
        self.assertTrue(lp.beat_is_complete_relationship(beat(link_bound, drag)))
        self.assertTrue(lp.beat_is_complete_relationship(beat(link, {
            "kind": "select", "id": "x2", "prompt": "p",
            "options": [{"value": "a", "label": "2", "highlight": ["n1"]}]})))
        # No credit: an experiment that does not touch the relationship.
        self.assertFalse(lp.beat_is_complete_relationship(beat(link, drag)))
        self.assertFalse(lp.beat_is_complete_relationship(beat(link, {
            "kind": "value", "id": "x2", "prompt": "p", "param": "kv",
            "options": [{"value": 2, "label": "2"}]})))
        # No credit: relationship with an illegal control.
        self.assertFalse(lp.beat_is_complete_relationship(beat(link_bound, dict(drag, start=200))))
        self.assertFalse(lp.beat_is_complete_relationship(beat(link_bound, dict(drag, step=0))))
        self.assertFalse(lp.beat_is_complete_relationship(beat(link_bound, {
            "kind": "drag", "id": "x3", "prompt": "p", "param": "P",
            "min": 0, "max": 160, "step": 5, "start": 60,
            "readouts": [{"label": "gap", "expr": "10 / (P - 60)"}]})))
        # No credit: no evidence (neither source id nor evidence text).
        no_evidence = beat(link)
        no_evidence.pop("sources")
        self.assertFalse(lp.beat_is_complete_relationship(no_evidence))
        # No credit: illustrative values left unlabeled.
        self.assertFalse(lp.beat_is_complete_relationship(
            beat(link, basis="illustration", caption="Two things joined.")))
        self.assertTrue(lp.beat_is_complete_relationship(
            beat(link, basis="illustration", caption="Example: two things joined.")))
        # Credit: compact partition (its groups ARE the control) and viewpoints.
        partition = beat([{
            "t": "partition", "id": "a", "items": 8, "itemLabel": "Q", "groupLabel": "KV",
            "groups": {"param": "kv", "start": 2, "choices": [2, 8, 1]},
        }])
        self.assertTrue(lp.beat_is_complete_relationship(partition))
        self.assertFalse(lp.beat_is_complete_relationship(beat([{
            "t": "partition", "id": "a", "items": 8, "itemLabel": "Q", "groupLabel": "KV",
            "groups": {"param": "kv", "start": 3, "choices": [3, 2]},
        }])))
        viewpoints = beat([
            {"t": "text", "id": "v1", "text": "She sealed a different letter hours earlier."},
            {"t": "text", "id": "v2", "text": "Every word of it is true."},
        ], {"kind": "select", "id": "x1", "prompt": "Who knows?",
            "options": [{"value": "hidden", "label": "Reveal", "reveal": ["v1"]}]})
        self.assertTrue(lp.beat_is_complete_relationship(viewpoints))
        self.assertFalse(lp.beat_is_complete_relationship(beat([
            {"t": "text", "id": "v1", "text": "a"},
            {"t": "text", "id": "v2", "text": "b"},
        ])))
        self.assertFalse(lp.beat_is_complete_relationship({"id": "b1"}))

    def test_table_opening_counts_as_complete_relationship(self):
        beat = {
            "id": "b1",
            "caption": "Read the circled rows.",
            "basis": "source",
            "sources": ["o1"],
            "elements": [{
                "t": "table",
                "id": "tbl1",
                "header": ["Metric", "2024"],
                "rows": [["Revenue", "150"]],
            }],
        }
        self.assertTrue(lp.beat_is_complete_relationship(beat))

    def test_repeated_table_does_not_bind_unrelated_experiment(self):
        table = {
            "t": "table",
            "id": "tbl1",
            "header": ["Metric", "2024"],
            "rows": [["Revenue", "150"]],
        }
        opening = {"id": "b1", "elements": [table]}
        experiment = {
            "id": "b2",
            "elements": [dict(table), {"t": "text", "id": "w1", "text": "unrelated"}],
            "interaction": {
                "kind": "select", "id": "x1", "prompt": "pick",
                "options": [{"value": "a", "label": "a", "highlight": ["w1"]}],
            },
        }
        self.assertFalse(lp.experiment_bound_to_opening(opening, experiment))

    def test_control_touching_repeated_table_binds_experiment(self):
        table = {
            "t": "table",
            "id": "tbl1",
            "header": ["Metric", "2024"],
            "rows": [["Revenue", "150"]],
        }
        repeated = dict(table)
        repeated["id"] = "tbl2"
        opening = {"id": "b1", "elements": [table]}
        experiment = {
            "id": "b2",
            "elements": [repeated],
            "interaction": {
                "kind": "select", "id": "x1", "prompt": "pick",
                "options": [{"value": "a", "label": "a", "highlight": ["tbl2"]}],
            },
        }
        self.assertTrue(lp.experiment_bound_to_opening(opening, experiment))

    def test_malformed_effect_entries_do_not_abort_binding_check(self):
        table = {
            "t": "table",
            "id": "tbl1",
            "header": ["Metric", "2024"],
            "rows": [["Revenue", "150"]],
        }
        repeated = dict(table)
        repeated["id"] = "tbl2"
        opening = {"id": "b1", "elements": [table]}
        base_interaction = {
            "kind": "select", "id": "x1", "prompt": "pick",
            "options": [
                {"value": "a", "label": "a", "highlight": ["tbl2"]},
                {"value": "b", "label": "b", "highlight": 5},
            ],
        }
        experiment = {"id": "b2", "elements": [repeated], "interaction": base_interaction}
        self.assertTrue(lp.experiment_bound_to_opening(opening, experiment))
        base_interaction["options"] = list(reversed(base_interaction["options"]))
        self.assertTrue(lp.experiment_bound_to_opening(opening, experiment))

    def test_partition_first_record_is_emitted_and_checks_pass(self):
        text = ndjson(
            {"id": "b1", "caption": "Source setting: 8 query heads grouped into 2 KV heads.",
             "basis": "source", "sources": ["o1"],
             "elements": [{
                 "t": "partition", "id": "a", "items": 8, "itemLabel": "query",
                 "groupLabel": "KV", "groups": {"param": "kv", "start": 2, "choices": [2, 8, 1]},
                 "prompt": "Change the number of KV heads (the 8 query heads stay put).",
                 "readouts": [{"label": "query per group", "expr": "8 / kv"}],
             }]},
            {"subject": "Grouped query attention", "depth": "relationship", "anchor": "o1"},
        )
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            lesson = self._stream(text, snapshots)
            self.assertEqual([b["id"] for b in lesson["beats"]], ["b1"])
            self.assertEqual(lesson["beats"][0]["elements"][0]["t"], "partition")
            checks = lp.relationship_first_checks(lesson, "8 query heads share 2 KV heads")
            self.assertTrue(all(checks.values()), checks)

    def test_unbound_later_experiment_is_dropped(self):
        text = ndjson(
            {"id": "b1", "caption": "Two parts joined.", "basis": "source", "sources": ["o1"],
             "elements": [{"t": "node", "id": "n1", "label": "a"},
                          {"t": "node", "id": "n2", "label": "b"},
                          {"t": "link", "from": "n1", "to": "n2", "style": "solid"}]},
            {"id": "b2", "caption": "Example: an unrelated control.",
             "basis": "illustration", "sources": ["o1"],
             "elements": [{"t": "node", "id": "n3", "label": "c"},
                          {"t": "node", "id": "n4", "label": "d"},
                          {"t": "link", "from": "n3", "to": "n4", "style": "solid", "when": "P >= 0"}],
             "interaction": {"kind": "drag", "id": "x1", "prompt": "p", "param": "P",
                             "min": 0, "max": 10, "step": 1, "start": 5}},
            {"id": "b3", "caption": "Prose after the drawing.", "basis": "source",
             "sources": ["o1"],
             "elements": [{"t": "text", "id": "w1", "text": "Still here."}]},
        )
        with mock.patch.dict(os.environ, self.SWITCH):
            snapshots = []
            usage = {}
            lesson = self._stream(text, snapshots, usage)
            self.assertEqual([b["id"] for b in lesson["beats"]], ["b1", "b3"])
            self.assertEqual(usage.get("dropped_beats"), 1)

    def test_relationship_first_checks_on_expensive_interaction_lesson(self):
        with mock.patch.dict(os.environ, self.SWITCH):
            lesson = self._stream(self.ECON_RECORDS, [])
        checks = lp.relationship_first_checks(lesson, "A price ceiling below equilibrium causes a shortage")
        self.assertTrue(all(checks.values()), checks)

    def test_relationship_first_checks_flag_missing_source_and_unbound(self):
        unbound = {"beats": [{
            "id": "b1", "caption": "Two things joined.", "basis": "source",
            "elements": [{"t": "node", "id": "n1", "label": "a"},
                         {"t": "node", "id": "n2", "label": "b"},
                         {"t": "link", "from": "n1", "to": "n2", "style": "solid"}],
        }]}
        checks = lp.relationship_first_checks(unbound)
        self.assertFalse(checks["source_evidence_present"])
        self.assertFalse(checks["source_setting_recoverable"])
        unlabeled = {"beats": [{
            "id": "b1", "caption": "Two things joined.", "basis": "illustration",
            "sources": ["o1"],
            "elements": [{"t": "node", "id": "n1", "label": "a"},
                         {"t": "node", "id": "n2", "label": "b"},
                         {"t": "link", "from": "n1", "to": "n2", "style": "solid"}],
        }]}
        self.assertFalse(lp.relationship_first_checks(unlabeled)["illustrative_labeled"])


def _circle_blocks(texts):
    blocks = [
        {"id": "o%d" % (i + 1), "text": t, "x": 0.2, "y": 0.3 + 0.05 * i, "w": 0.5, "h": 0.02}
        for i, t in enumerate(texts)
    ]
    return lp.build_lesson_context(
        kind="circle", question="", blocks=blocks,
        selection={"crop": {"x": 0.2, "y": 0.25, "w": 0.55, "h": 0.18},
                   "ocr_blocks": blocks, "verified": True, "prompt": ""},
    )


class RepresentationChoiceTest(unittest.TestCase):
    """LENS_LEARNING_PLAN §3.1: choose by relationship, never by subject."""

    def test_choose_representation_by_relationship(self):
        cases = [
            (["The derivative of x^2 is 2x"], "plot"),
            (["y = 2x + 1"], "plot"),
            (["Binary search: check the middle, discard the half that cannot hold "
              "the target, repeat until one item remains."], "sequence"),
            (["1. Check the middle", "2. Discard the half that cannot hold the target",
              "3. Repeat until one item remains"], "sequence"),
            (["ELENA: And every word of it is true. "
              "(She sealed a different letter hours earlier.)"], "viewpoints"),
            (["Iago speaks aside to the audience"], "viewpoints"),
            (["8 query heads share 2 KV heads"], "partition"),
            (["12 jobs split evenly between 3 workers"], "partition"),
            (["2x + 3 = 11"], "equation"),
            (["Alpha connects to Beta", "Beta connects to Gamma"], "network"),
            (["The poet writes about grief."], "text"),
        ]
        for texts, expected in cases:
            ctx = _circle_blocks(texts)
            got = lp.choose_representation(ctx)
            self.assertEqual(got["kind"], expected, texts)
            self.assertTrue(got["reason"], texts)

    def test_counterexample_shared_resources_does_not_pick_network(self):
        # Two source blocks used to become nodes + link. The shared-resource
        # relationship must become a partition: a network would obscure how
        # the items regroup.
        ctx = _circle_blocks([
            "8 query heads share 2 KV heads",
            "The chapter continues on the next page.",
        ])
        self.assertEqual(lp.choose_representation(ctx)["kind"], "partition")
        lesson = lp.local_lesson(ctx)
        opening = lesson["beats"][0]
        kinds = [e["t"] for e in opening["elements"]]
        self.assertEqual(kinds, ["partition"])
        self.assertNotIn("node", kinds)
        self.assertNotIn("link", kinds)
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])
        part = opening["elements"][0]
        self.assertEqual(part["items"], 8)
        self.assertEqual(part["groups"]["start"], 2)
        self.assertIn(2, part["groups"]["choices"])
        for k in part["groups"]["choices"]:
            self.assertEqual(part["items"] % k, 0)
        self.assertIn("2", opening["caption"])  # source setting stays visible

    def test_counterexample_ordered_elimination_does_not_pick_network(self):
        ctx = _circle_blocks([
            "Binary search: check the middle, discard the half that cannot hold "
            "the target, repeat until one item remains.",
            "The chapter continues on the next page.",
        ])
        self.assertEqual(lp.choose_representation(ctx)["kind"], "sequence")
        lesson = lp.local_lesson(ctx)
        opening = lesson["beats"][0]
        kinds = [e["t"] for e in opening["elements"]]
        self.assertIn("sequence", kinds)
        self.assertNotIn("node", kinds)
        self.assertNotIn("link", kinds)
        self.assertGreaterEqual(len(opening["elements"][0]["items"]), 2)
        res = lc.validate_lesson(lesson, source_ids=["o1", "o2"], verified_crop=True)
        self.assertTrue(res["ok"], res["errors"])

    def test_local_plot_viewpoints_and_partition_validate(self):
        for texts, expected_kind, element_kind in (
            (["The derivative of x^2 is 2x"], "plot", "plot"),
            (["ELENA: And every word of it is true. "
              "(She sealed a different letter hours earlier.)"], "viewpoints", "text"),
            (["8 query heads share 2 KV heads"], "partition", "partition"),
        ):
            ctx = _circle_blocks(texts)
            lesson = lp.local_lesson(ctx)
            self.assertEqual(lp.choose_representation(ctx)["kind"], expected_kind, texts)
            kinds = [e["t"] for e in lesson["beats"][0]["elements"]]
            self.assertIn(element_kind, kinds, texts)
            self.assertNotIn("link", kinds, texts)
            res = lc.validate_lesson(lesson, source_ids=["o1"], verified_crop=True)
            self.assertTrue(res["ok"], res["errors"])
            checks = lp.relationship_first_checks(lesson, " ".join(texts))
            self.assertTrue(all(checks.values()), (texts, checks))

    def test_derivative_plot_control_changes_slope(self):
        ctx = _circle_blocks(["The derivative of x^2 is 2x"])
        lesson = lp.local_lesson(ctx)
        opening = lesson["beats"][0]
        plot = opening["elements"][0]
        drag = opening["interaction"]
        self.assertEqual(drag["kind"], "drag")
        self.assertEqual(drag["param"], "p")
        self.assertLess(drag["min"], drag["max"])
        self.assertLessEqual(drag["min"], drag["start"], drag["max"])
        # The tangent at p=1 is 2x - 1, and the readout reports slope 2.
        tangent = next(c for c in plot["curves"] if c["label"] == "tangent")
        ast = lc.compile_expr(tangent["expr"], {"p", "x"})["ast"]
        self.assertAlmostEqual(lc.eval_expr(ast, {"p": 1.0, "x": 2.0}), 3.0)
        slope = lc.compile_expr(drag["readouts"][0]["expr"], {"p"})["ast"]
        self.assertAlmostEqual(lc.eval_expr(slope, {"p": 2.0}), 4.0)

    def test_viewpoint_select_reveals_hidden_text(self):
        ctx = _circle_blocks(["Iago speaks aside to the audience"])
        lesson = lp.local_lesson(ctx)
        opening = lesson["beats"][0]
        ids = [e["id"] for e in opening["elements"]]
        self.assertEqual(ids, ["n1", "n2", "v1", "v2"])
        inter = opening["interaction"]
        self.assertEqual(inter["kind"], "select")
        reveals = [rid for o in inter["options"] for rid in (o.get("reveal") or [])]
        self.assertIn("v2", reveals)


class FollowupTest(unittest.TestCase):
    def test_followup_requires_prior(self):
        ctx = lp.build_lesson_context(kind="followup", question="why?", blocks=BLOCKS,
                                      prior=None, followup=True)
        with self.assertRaises(lp.LessonPlanError):
            lp.stream_lesson(None, ctx, None)

    def test_local_followup_answers_from_prior(self):
        prior = {"subject": "Hydrogen bonding",
                 "beats": [{"id": "b1", "caption": "A dashed link joins molecules."}],
                 "params": {}}
        ctx = lp.build_lesson_context(kind="followup", question="why dashed?",
                                      blocks=BLOCKS, prior=prior, followup=True)
        lesson = lp.stream_lesson(None, ctx, None)
        self.assertTrue(lesson["beats"])
        self.assertIn("dashed", lesson["beats"][0]["caption"].lower())


class FourModalityPlannerTest(unittest.TestCase):
    def test_prompt_new_element_examples_validate(self):
        def example(marker):
            line = next(l for l in lp.SYSTEM_PROMPT.splitlines() if marker in l and l.startswith("- {"))
            return json.loads(line[2:])

        node_line = next(l for l in lp.SYSTEM_PROMPT.splitlines() if '"t":"node"' in l and l.startswith("- {"))
        self.assertIn('"icon":"bulb"', node_line)
        self.assertIn('"style":"editorial|card|glyph|badge"', node_line)
        artwork = example('"t":"artwork"')
        particles = example('"t":"particles"')
        stage = example('"t":"stage"')
        storyboard = example('"t":"storyboard"')
        illustration = example('"t":"illustration"')
        node = {"t": "node", "id": "n1", "label": "Energy", "shape": "pill", "icon": "bulb", "style": "editorial", "tone": 1}
        for elem in (node, artwork, particles, stage, storyboard, illustration):
            lesson = {
                "v": 2,
                "subject": "Modality example",
                "depth": "relationship",
                "beats": [{
                    "id": "b1",
                    "caption": "Example visual.",
                    "basis": "illustration",
                    "elements": [elem],
                }],
            }
            res = lc.validate_lesson(lesson, source_ids=["o1"], verified_crop=True)
            self.assertTrue(res["ok"], (elem.get("t"), res["errors"]))

    def test_prompt_includes_four_modalities_and_pedagogy_and_swaps_intact(self):
        for marker in (
            "4-MODALITY ROUTER",
            "Precision Math & Logic Board",
            "60 fps Explorable Toybox",
            "Instant Cutaway SVG",
            "Two-Layer Illustration",
            "Living Margin / Clean Icons",
            "NO text, NO labels, NO numbers",
            '"predict"',
            '"aha"',
            '"depth_tier"',
            '"terms"',
            '"animate": true',
            '"fills"',
            '"draggable": true',
        ):
            self.assertIn(marker, lp.SYSTEM_PROMPT)
        # Relationship-first swaps still cleanly replace both target substrings.
        self.assertIn(lp._PROMPT_RULES_TODAY, lp.SYSTEM_PROMPT)
        with mock.patch.dict(os.environ, {"HONEYCOMB_RELATIONSHIP_FIRST": "1"}):
            swapped = lp.lesson_system_prompt()
        self.assertNotIn(lp._PROMPT_RULES_TODAY, swapped)
        self.assertIn("First line, the COMPLETE RELATIONSHIP", swapped)
        self.assertNotIn("- The preview beat needs no interaction", swapped)
        self.assertIn("4-MODALITY ROUTER", swapped)
        self.assertIn("flags.blank_circle", swapped)

    def test_relationship_element_kinds_and_complete_checks(self):
        for kind in ("artwork", "illustration", "particles", "stage", "storyboard"):
            self.assertIn(kind, lp._RELATIONSHIP_ELEMENT_KINDS)

        def beat(elem, interaction=None):
            out = {
                "id": "b1",
                "caption": "Example: visual check.",
                "basis": "source",
                "sources": ["o1"],
                "elements": [elem],
            }
            if interaction is not None:
                out["interaction"] = interaction
            return out

        aw = {"t": "artwork", "id": "aw1", "shapes": [{"kind": "circle", "cx": 50, "cy": 50, "r": 20}]}
        self.assertTrue(lp.beat_is_complete_relationship(beat(aw)))
        self.assertFalse(lp.beat_is_complete_relationship(beat({"t": "artwork", "id": "aw2", "shapes": []})))

        ill = {"t": "illustration", "id": "il1", "prompt": "Cutaway diagram of a volcano"}
        self.assertTrue(lp.beat_is_complete_relationship(beat(ill)))
        self.assertFalse(lp.beat_is_complete_relationship(
            beat({"t": "illustration", "id": "il2", "prompt": "short"})
        ))

        parts = {
            "t": "particles", "id": "pt1",
            "compartments": [{"id": "l", "label": "left"}, {"id": "r", "label": "right"}],
            "species": [{"id": "w", "label": "water", "radius": 4, "counts": ["10", "5"]}],
        }
        self.assertTrue(lp.beat_is_complete_relationship(beat(parts)))
        self.assertFalse(lp.beat_is_complete_relationship(beat({
            "t": "particles", "id": "pt2",
            "compartments": [{"id": "l", "label": "left"}, {"id": "r", "label": "right"}],
            "species": [{"id": "w", "label": "water", "radius": 4, "counts": ["10"]}],
        })))

        stage = {
            "t": "stage", "id": "st1",
            "objects": [{"id": "b1", "kind": "bar", "x": 180, "y": 110, "w": 200, "h": 10, "angle": "theta"}],
        }
        drag_theta = {
            "kind": "drag", "id": "x1", "prompt": "Tilt it.", "param": "theta",
            "min": -20, "max": 20, "step": 1, "start": 0,
        }
        self.assertTrue(lp.beat_is_complete_relationship(beat(stage, drag_theta)))
        self.assertFalse(lp.beat_is_complete_relationship(beat({"t": "stage", "id": "st2", "objects": []})))

        sb = {
            "t": "storyboard", "id": "sb1", "layout": "split",
            "panels": [
                {"id": "p1", "title": "Said", "speech": "All is well."},
                {"id": "p2", "title": "Thought", "speech": "Not for long.", "when": "reveal > 0"},
            ],
        }
        drag_reveal = {
            "kind": "drag", "id": "x2", "prompt": "Reveal.", "param": "reveal",
            "min": 0, "max": 1, "step": 1, "start": 0,
        }
        self.assertTrue(lp.beat_is_complete_relationship(beat(sb, drag_reveal)))
        self.assertFalse(lp.beat_is_complete_relationship(beat({
            "t": "storyboard", "id": "sb2", "panels": [{"id": "p1", "title": "Only one"}],
        })))

    def test_element_mentions_param_scans_new_fields(self):
        self.assertTrue(lp._element_mentions_param({
            "t": "artwork", "id": "aw1",
            "shapes": [{"kind": "ellipse", "cx": 50, "cy": 50, "rx": 20, "ry": 10, "scale": "0.8 + pressure / 100"}],
        }, "pressure"))
        self.assertTrue(lp._element_mentions_param({
            "t": "artwork", "id": "aw1",
            "shapes": [{"kind": "circle", "cx": 50, "cy": 50, "r": 10, "when": "erupt == 1"}],
        }, "erupt"))
        self.assertTrue(lp._element_mentions_param({
            "t": "illustration", "id": "il1", "prompt": "Cutaway volcano",
            "regions": [{"id": "r1", "label": "Vent", "x": 0.5, "y": 0.5, "when": "pressure > 2"}],
        }, "pressure"))
        self.assertTrue(lp._element_mentions_param({
            "t": "illustration", "id": "il1", "prompt": "Cutaway volcano",
            "flows": [{"from": "r1", "to": "r2", "speed": "flowRate * 2"}],
        }, "flowRate"))
        self.assertTrue(lp._element_mentions_param({
            "t": "particles", "id": "pt1",
            "species": [{"id": "w", "counts": ["c", "10 - c"]}],
        }, "c"))
        self.assertTrue(lp._element_mentions_param({
            "t": "particles", "id": "pt1",
            "species": [{"id": "w", "counts": ["5"], "speed": "temp / 2"}],
        }, "temp"))
        self.assertTrue(lp._element_mentions_param({
            "t": "particles", "id": "pt1",
            "flux": {"expr": "leftConc - rightConc"},
        }, "rightConc"))
        self.assertTrue(lp._element_mentions_param({
            "t": "stage", "id": "st1",
            "objects": [{"id": "beam", "kind": "bar", "angle": "tilt * 2"}],
        }, "tilt"))
        self.assertTrue(lp._element_mentions_param({
            "t": "stage", "id": "st1",
            "objects": [{"id": "beam", "kind": "bar", "when": "showBeam == 1"}],
        }, "showBeam"))
        self.assertTrue(lp._element_mentions_param({
            "t": "storyboard", "id": "sb1",
            "panels": [{"id": "p1", "title": "A", "when": "act >= 2"}],
        }, "act"))
        self.assertTrue(lp._element_mentions_param({
            "t": "plot", "id": "p1",
            "fills": [{"between": [0, 1], "from": "a", "to": "b"}],
        }, "a"))
        self.assertTrue(lp._element_mentions_param({
            "t": "plot", "id": "p1",
            "fills": [{"between": [0, 1], "from": "a", "to": "b"}],
        }, "b"))
        self.assertFalse(lp._element_mentions_param({
            "t": "plot", "id": "p1",
            "fills": [{"between": [0, 1], "from": "a", "to": "b"}],
        }, "z"))

    def test_choose_representation_new_modalities(self):
        cases = [
            (["Osmosis moves water across a semipermeable membrane"], "particles"),
            (["Gas law collisions increase when temperature rises"], "particles"),
            (["A lever balances torque around its fulcrum"], "stage"),
            (["Light bends through a prism via refraction"], "stage"),
            (["Cross-section of a volcano showing the magma chamber"], "artwork"),
            (["Heart valve anatomy controls blood flow direction"], "artwork"),
            (["A coral reef ecosystem sustains diverse marine life"], "illustration"),
            (["A Roman aqueduct carried water across valleys"], "illustration"),
        ]
        for texts, expected in cases:
            ctx = _circle_blocks(texts)
            got = lp.choose_representation(ctx)
            self.assertEqual(got["kind"], expected, texts)
            self.assertTrue(got["reason"], texts)


if __name__ == "__main__":
    unittest.main()
