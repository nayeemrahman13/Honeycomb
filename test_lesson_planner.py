"""Offline unit tests for the Canvas v2 lesson planner.

No model, network, capture or API key: the streaming client is a fake that
replays fixed NDJSON chunks. Run:
    python3 -m unittest -q test_lesson_planner
"""
import json
import unittest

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


if __name__ == "__main__":
    unittest.main()
