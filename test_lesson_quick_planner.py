"""Offline tests for the opt-in Quick Explain planner path.

No model, network, capture or API key: the streaming client is a fake that
replays fixed NDJSON chunks. The real lesson_quick_checks refinement module
and real lesson_contract validation run end to end. Run:
    python3 -m unittest -q test_lesson_quick_planner
"""
import copy
import json
import unittest
from pathlib import Path

import lesson_contract as lc
import lesson_planner as lp
import lesson_quick_checks as lq

ROOT = Path(__file__).resolve().parent
LIVE_OSMOSIS = ROOT / "render-review" / "v2-showcase" / "live_osmosis.json"

EQUATION_BLOCKS = [
    {"id": "o1", "text": "2x + 3 = 11", "x": 0.2, "y": 0.3, "w": 0.2, "h": 0.02},
    {"id": "o2", "text": "solve for x", "x": 0.2, "y": 0.35, "w": 0.2, "h": 0.02},
]
PLOT_BLOCKS = [
    {"id": "o1", "text": "As x grows, y = 2*x + 1", "x": 0.2, "y": 0.3, "w": 0.3, "h": 0.02},
]
PARTICLES_BLOCKS = [
    {"id": "o1", "text": "Water moves by osmosis across the membrane toward the higher solute concentration.",
     "x": 0.1, "y": 0.3, "w": 0.5, "h": 0.02},
]
STAGE_BLOCKS = [
    {"id": "o1", "text": "A lever turns around its fulcrum; the load pushes the long beam down.",
     "x": 0.1, "y": 0.3, "w": 0.5, "h": 0.02},
]
ARTWORK_BLOCKS = [
    {"id": "o1", "text": "The volcano's conduit carries magma from the chamber to the surface.",
     "x": 0.1, "y": 0.3, "w": 0.5, "h": 0.02},
]
ASIDE_BLOCKS = [
    {"id": "o1", "text": "Iago (aside): he trusts me fully.", "x": 0.1, "y": 0.3, "w": 0.3, "h": 0.02},
    {"id": "o2", "text": "Othello hears only the praise.", "x": 0.1, "y": 0.35, "w": 0.3, "h": 0.02},
]
DEFINITION_BLOCKS = [
    {"id": "o1", "text": "An allele is a variant form of a single gene.", "x": 0.1, "y": 0.3, "w": 0.4, "h": 0.02},
]
NETWORK_BLOCKS = [
    {"id": "o1", "text": "Mitosis keeps all 46 chromosomes.", "x": 0.1, "y": 0.3, "w": 0.3, "h": 0.02},
    {"id": "o2", "text": "Meiosis ends with 23 chromosomes.", "x": 0.1, "y": 0.35, "w": 0.3, "h": 0.02},
]
UNSUPPORTED_BLOCKS = [
    {"id": "o1", "text": "The coral reef shelters a crowded ecosystem.", "x": 0.1, "y": 0.3, "w": 0.4, "h": 0.02},
]
PARTITION_BLOCKS = [
    {"id": "o1", "text": "12 players share 3 teams equally.", "x": 0.1, "y": 0.3, "w": 0.4, "h": 0.02},
]
PLAIN_BLOCKS = [
    {"id": "o1", "text": "The poet writes about grief.", "x": 0.1, "y": 0.3, "w": 0.3, "h": 0.02},
]

QUICK_FLAG = {"quick_explain": True}
CROP_IMAGE = "data:image/png;base64,QUJD"


def selection_for(blocks, verified=True):
    return {
        "crop": {"x": 0.1, "y": 0.28, "w": 0.55, "h": 0.12},
        "ocr_blocks": [dict(b) for b in blocks],
        "verified": verified,
        "prompt": "",
    }


def quick_ctx(blocks, question="", flags=None, **extra):
    return lp.build_lesson_context(
        kind="circle", question=question, blocks=blocks,
        selection=selection_for(blocks),
        flags=dict(QUICK_FLAG if flags is None else flags), **extra
    )


def plain_ctx(blocks, question=""):
    return lp.build_lesson_context(
        kind="circle", question=question, blocks=blocks,
        selection=selection_for(blocks),
    )


def crop_only_ctx(question="", crop_image=CROP_IMAGE, flags=None):
    return lp.build_lesson_context(
        kind="circle", question=question, blocks=[],
        selection={"crop": {"x": 0.3, "y": 0.3, "w": 0.2, "h": 0.2},
                   "ocr_blocks": [], "verified": True, "prompt": ""},
        flags=dict(QUICK_FLAG if flags is None else flags),
        crop_image=crop_image,
    )


class FakeQuickClient:
    """Duck-typed planner client: replays NDJSON text in small chunks."""

    def __init__(self, text, exc=None, chunk=7):
        self.text = text
        self.exc = exc
        self.chunk = chunk
        self.calls = 0
        self.messages = None
        self.last_usage = {"prompt_tokens": 60, "completion_tokens": 180,
                           "total_tokens": 240, "model": "fake-model"}

    def stream_json(self, messages, on_delta):
        self.calls += 1
        self.messages = messages
        for i in range(0, len(self.text), self.chunk):
            on_delta(self.text[i:i + self.chunk])
        if self.exc is not None:
            raise self.exc
        return self.text


def assert_valid(testcase, lesson, ctx):
    chk = lc.validate_lesson(lesson, source_ids=lp.source_ids(ctx),
                             verified_crop=lp.verified_crop(ctx))
    testcase.assertTrue(chk["ok"], chk["errors"])
    return lesson


def ndjson(*records):
    return "\n".join(json.dumps(r) for r in records)


def element_kinds(lesson):
    return {e.get("t") for e in lesson["beats"][0].get("elements") or []}


# Complete, contract-valid quick beats per representation.

EQUATION_BEAT = {
    "id": "b1",
    "caption": "Both sides stay equal: take 3 from each, then split both sides by 2.",
    "basis": "source",
    "sources": ["o1"],
    "elements": [{"t": "equation", "id": "e1", "expression": "2x + 3 = 11"}],
}

PLOT_BEAT = {
    "id": "b1",
    "caption": "y rises two for every one of x: drag the point to see it climb.",
    "basis": "source",
    "sources": ["o1"],
    "elements": [{
        "t": "plot", "id": "p1",
        "x": {"min": -3, "max": 3, "label": "x"},
        "y": {"min": -6, "max": 8, "label": "y"},
        "curves": [{"expr": "2*x + 1", "label": "y = 2*x + 1"}],
        "points": [{"x": "p", "y": "2*p + 1", "label": ""}],
    }],
    "interaction": {
        "kind": "drag", "id": "x1", "prompt": "Drag the point along the curve.",
        "param": "p", "min": -3, "max": 3, "step": 0.1, "start": 1,
        "readouts": [{"label": "y", "expr": "2*p + 1"}],
    },
}

PARTICLES_BEAT = {
    "id": "b1",
    "caption": "Example: with 2 solute on the left and 10 on the right, water nets rightward.",
    "basis": "illustration",
    "sources": ["o1"],
    "elements": [{
        "t": "particles", "id": "pt1",
        "compartments": [
            {"id": "left", "label": "low solute", "tone": 0},
            {"id": "right", "label": "high solute", "tone": 1},
        ],
        "membrane": {"style": "selective", "pores": 4, "label": "semipermeable"},
        "species": [
            {"id": "w", "label": "water", "radius": 4, "tone": 0, "crosses": True,
             "counts": ["14", "8"], "speed": "1.2"},
            {"id": "s", "label": "solute", "radius": 7, "tone": 2, "crosses": False,
             "counts": ["2", "10"], "speed": "0.7"},
        ],
        "flux": {"expr": "(10 > 2) - (10 < 2)", "label": "net water direction"},
    }],
}

STAGE_BEAT = {
    "id": "b1",
    "caption": "The load tips the beam down around the fixed fulcrum.",
    "basis": "source",
    "sources": ["o1"],
    "elements": [{
        "t": "stage", "id": "st1", "width": 360, "height": 220,
        "objects": [
            {"id": "fulc", "kind": "triangle", "x": 180, "y": 155, "w": 32, "h": 28, "tone": 0},
            {"id": "beam", "kind": "bar", "x": 180, "y": 136, "w": 240, "h": 10, "angle": "0", "tone": 1},
            {"id": "wt", "kind": "weight", "attach": "beam.left", "w": 26, "h": 26, "tone": 2, "label": "load"},
        ],
    }],
}

ARTWORK_BEAT = {
    "id": "b1",
    "caption": "The conduit carries magma from the chamber toward the surface.",
    "basis": "source",
    "sources": ["o1"],
    "elements": [{
        "t": "artwork", "id": "aw1", "width": 400, "height": 280, "bg": "sky",
        "shapes": [
            {"kind": "polygon", "points": [[0, 200], [400, 200], [400, 280], [0, 280]], "fill": "#6c584c"},
            {"kind": "polygon", "region": "magma", "points": [[90, 200], [185, 80], [215, 80], [310, 200]],
             "fill": "#4a4e69"},
            {"kind": "ellipse", "region": "magma", "cx": 200, "cy": 240, "rx": 56, "ry": 20, "fill": "#e76f51"},
        ],
        "regions": [{"id": "magma", "label": "Magma chamber", "x": 0.5, "y": 0.85, "tone": 1,
                     "detail": "Pressurized molten rock"}],
        "flows": [],
    }],
}

STORYBOARD_BEAT = {
    "id": "b1",
    "caption": "Only the audience hears the aside; Othello does not.",
    "basis": "source",
    "sources": ["o1"],
    "elements": [{
        "t": "storyboard", "id": "sb1", "layout": "split",
        "panels": [
            {"id": "p1", "title": "Public speech", "actor": "Iago", "icon": "speech", "tone": 0,
             "speech": "The praise Othello hears", "quote": "he trusts me fully", "status": "known"},
            {"id": "p2", "title": "Hidden aside", "actor": "Iago", "icon": "eye", "tone": 2,
             "speech": "What only the audience hears", "status": "hidden"},
        ],
    }],
}

NETWORK_BEAT = {
    "id": "b1",
    "caption": "Mitosis keeps the chromosome number; meiosis halves it.",
    "basis": "source",
    "sources": ["o1", "o2"],
    "elements": [
        {"t": "node", "id": "n1", "label": "mitosis: 46 to 46", "shape": "box", "tone": 0},
        {"t": "node", "id": "n2", "label": "meiosis: 46 to 23", "shape": "box", "tone": 2},
        {"t": "link", "from": "n1", "to": "n2", "style": "solid", "label": "same start"},
    ],
}

DEFINITION_BEAT = {
    "id": "b1",
    "caption": "An allele is one variant form of a single gene.",
    "basis": "source",
    "sources": ["o1"],
    "elements": [{"t": "text", "id": "w1", "text": "a variant form of a single gene",
                  "style": "ink", "mark": "underline"}],
}

CROP_ONLY_BEAT = {
    "id": "b1",
    "caption": "The circled drawing shows a lever beam resting on its support.",
    "basis": "interpretation",
    "sources": [],
    "elements": [{"t": "text", "id": "w1", "text": "A beam pivoting on a fixed support.",
                  "style": "ink"}],
}

RASTER_BEAT = {
    "id": "b1",
    "caption": "Example: a coral reef cutaway.",
    "basis": "illustration",
    "sources": ["o1"],
    "elements": [{"t": "illustration", "id": "il1",
                  "prompt": "Cutaway of a coral reef ecosystem",
                  "style": "cutaway", "aspect": "4:3", "alt": "Coral reef"}],
}


class QuickFlagGateTest(unittest.TestCase):
    def test_flag_gates_to_fresh_circle_only(self):
        self.assertTrue(lp.quick_explain_enabled(quick_ctx(DEFINITION_BLOCKS)))
        self.assertFalse(lp.quick_explain_enabled(plain_ctx(DEFINITION_BLOCKS)))
        # Any other kind, or a follow-up, keeps the full lesson path.
        for kind in ("ask", "automatic"):
            ctx = lp.build_lesson_context(
                kind=kind, blocks=DEFINITION_BLOCKS, selection=selection_for(DEFINITION_BLOCKS),
                flags=dict(QUICK_FLAG))
            self.assertFalse(lp.quick_explain_enabled(ctx))
        followup = quick_ctx(DEFINITION_BLOCKS, followup=True, prior={"subject": "s", "beats": []})
        self.assertFalse(lp.quick_explain_enabled(followup))

    def test_flag_requires_explicit_boolean_true(self):
        for value in (1, "true", "yes", [True], {"on": True}):
            ctx = quick_ctx(DEFINITION_BLOCKS, flags={"quick_explain": value})
            self.assertFalse(lp.quick_explain_enabled(ctx), value)
        self.assertTrue(lp.quick_explain_enabled(quick_ctx(DEFINITION_BLOCKS)))

    def test_quick_branch_taken_only_with_flag(self):
        with_flag, without_flag = quick_ctx(EQUATION_BLOCKS), plain_ctx(EQUATION_BLOCKS)
        client_flag = FakeQuickClient(ndjson(EQUATION_BEAT))
        client_plain = FakeQuickClient(ndjson(EQUATION_BEAT))
        lp.stream_lesson(client_flag, with_flag)
        lp.stream_lesson(client_plain, without_flag)
        self.assertIn("quick tutor", client_flag.messages[0]["content"])
        self.assertNotIn("quick tutor", client_plain.messages[0]["content"])
        self.assertIn("blackboard", client_plain.messages[0]["content"])
        self.assertEqual(client_flag.calls, 1)
        self.assertEqual(client_plain.calls, 1)


class QuickTokenCapTest(unittest.TestCase):
    def test_routine_cap_aims_at_the_150_350_hypothesis(self):
        self.assertIsInstance(lp.QUICK_MAX_OUTPUT_TOKENS, int)
        self.assertGreaterEqual(lp.QUICK_MAX_OUTPUT_TOKENS, 150)
        self.assertLessEqual(lp.QUICK_MAX_OUTPUT_TOKENS, 350)

    def test_geometry_gets_the_larger_hard_cap(self):
        self.assertGreater(lp.QUICK_GEOMETRY_MAX_OUTPUT_TOKENS, lp.QUICK_MAX_OUTPUT_TOKENS)
        self.assertEqual(lp.quick_output_token_cap(quick_ctx(STAGE_BLOCKS)),
                         lp.QUICK_GEOMETRY_MAX_OUTPUT_TOKENS)
        self.assertEqual(lp.quick_output_token_cap(quick_ctx(ARTWORK_BLOCKS)),
                         lp.QUICK_GEOMETRY_MAX_OUTPUT_TOKENS)
        self.assertEqual(lp.quick_output_token_cap(quick_ctx(EQUATION_BLOCKS)),
                         lp.QUICK_MAX_OUTPUT_TOKENS)
        self.assertEqual(lp.quick_output_token_cap(quick_ctx(PARTICLES_BLOCKS)),
                         lp.QUICK_MAX_OUTPUT_TOKENS)
        # An illustration-hinted topic redirects to vector artwork, not raster.
        self.assertEqual(lp.quick_output_token_cap(quick_ctx(UNSUPPORTED_BLOCKS)),
                         lp.QUICK_GEOMETRY_MAX_OUTPUT_TOKENS)
        # Ambiguous selections choose among compact records, not geometry.
        self.assertEqual(lp.quick_output_token_cap(crop_only_ctx()),
                         lp.QUICK_MAX_OUTPUT_TOKENS)


class QuickPromptTest(unittest.TestCase):
    SUBJECTS = [
        ("equation", EQUATION_BLOCKS),
        ("plot", PLOT_BLOCKS),
        ("particles", PARTICLES_BLOCKS),
        ("stage", STAGE_BLOCKS),
        ("artwork", ARTWORK_BLOCKS),
        ("viewpoints", ASIDE_BLOCKS),
        ("network", NETWORK_BLOCKS),
        ("text", DEFINITION_BLOCKS),
    ]

    def test_prompt_is_representation_specific(self):
        for expected, blocks in self.SUBJECTS:
            ctx = quick_ctx(blocks)
            spec = lp._representation_spec(ctx)
            self.assertEqual(spec["kind"], expected, blocks[0]["text"])
            system = lp.quick_system_prompt(expected)
            self.assertIn("exactly ONE JSON record", system)
            grammar_key_marker = {
                "equation": '"t":"equation"',
                "plot": '"t":"plot"',
                "particles": '"t":"particles"',
                "stage": '"t":"stage"',
                "artwork": '"t":"artwork"',
                "viewpoints": '"t":"storyboard"',
                "network": '"t":"link"',
                "text": '"t":"text"',
            }[expected]
            self.assertIn(grammar_key_marker, system)

    def test_prompt_never_asks_for_image_generation(self):
        for expected, blocks in self.SUBJECTS:
            system = lp.quick_system_prompt(expected)
            self.assertNotIn('"t":"illustration"', system)
            self.assertNotIn("image-generation", system.replace(
                "Never emit an \"illustration\" element or any image-generation prompt", ""))
        # And the quick rules forbid it outright.
        self.assertIn("Never emit an \"illustration\" element", lp.quick_system_prompt("artwork"))
        self.assertIn('"illustration"', lp.quick_system_prompt("choice"))  # forbidden in rules
        self.assertIn("Never emit an \"illustration\" element", lp.quick_system_prompt("choice"))

    def test_icons_match_contract_and_no_template_leaks(self):
        for kind in list(lp._QUICK_GRAMMARS):
            system = lp.quick_system_prompt(kind)
            self.assertNotIn("%s", system, kind)
            self.assertNotIn("%d", system, kind)
        for kind in ("text", "network"):
            system = lp.quick_system_prompt(kind)
            for icon in lc.NODE_ICONS:
                self.assertIn(icon, system, (kind, icon))

    def test_particle_prompt_teaches_direction_not_constant_flux(self):
        quick = lp.quick_system_prompt("particles")
        self.assertNotIn('"expr":"6"', quick)
        self.assertIn("direction only", quick)
        self.assertIn("never a constant magnitude", quick)

    def test_equation_prompt_is_consistent(self):
        system = lp.quick_system_prompt("equation")
        self.assertIn("ELEMENTS (1..3", system)
        self.assertIn("without a step control emit exactly ONE", system)
        self.assertIn("every revealed id must be an equation element IN THIS SAME record", system)
        self.assertNotIn("ELEMENT (exactly one)", system)

    def test_illustration_hint_redirects_to_safe_vector(self):
        ctx = quick_ctx(UNSUPPORTED_BLOCKS)
        self.assertEqual(lp._representation_spec(ctx)["kind"], "illustration")
        quick = lp._quick_representation_spec(ctx)
        self.assertEqual(quick["kind"], "artwork")
        system = lp.quick_system_prompt(quick["kind"])
        self.assertIn('"t":"artwork"', system)
        self.assertNotIn('"t":"illustration"', system)
        payload = lp.quick_context_for_model(ctx)
        self.assertEqual(payload["representation"]["kind"], "artwork")
        messages = lp.build_quick_messages(ctx)
        self.assertIn('"t":"artwork"', messages[0]["content"])

    def test_ambiguous_inputs_offer_compact_records_or_direct_answer(self):
        ink_flags = {"quick_explain": True, "has_user_ink": True}
        for ctx in (crop_only_ctx(question="What is this?"),
                    quick_ctx(DEFINITION_BLOCKS, flags=ink_flags, crop_image=CROP_IMAGE)):
            spec = lp._quick_representation_spec(ctx)
            self.assertEqual(spec["kind"], "choice")
            system = lp.quick_system_prompt(spec["kind"])
            for marker in ("Direct answer", "Equation", "Plot", "Sequence",
                           "Partition", "Storyboard", "Particles", "Stage",
                           "Artwork", "Nodes+links"):
                self.assertIn(marker, system)
            payload = lp.quick_context_for_model(ctx)
            self.assertEqual(payload["representation"]["kind"], "choice")
            self.assertIn("choice", lp.build_quick_messages(ctx)[0]["content"].lower())

    def test_comparison_and_definition_questions_override_narrow_grammar(self):
        compare = quick_ctx(PARTICLES_BLOCKS, question="Compare osmosis and diffusion.")
        self.assertEqual(lp._representation_spec(compare)["kind"], "particles")
        self.assertEqual(lp._quick_representation_spec(compare)["kind"], "network")
        self.assertIn('"t":"link"', lp.build_quick_messages(compare)[0]["content"])
        define = quick_ctx(PARTICLES_BLOCKS, question="What is osmosis?")
        self.assertEqual(lp._representation_spec(define)["kind"], "particles")
        self.assertEqual(lp._quick_representation_spec(define)["kind"], "text")
        self.assertIn('"t":"text"', lp.build_quick_messages(define)[0]["content"])
        # Explicit source relationships stay put: a narrow cue is overridden,
        # not a stated equation.
        eq = quick_ctx(EQUATION_BLOCKS, question="What is x?")
        self.assertEqual(lp._representation_spec(eq)["kind"], "equation")

    def test_quick_prompt_is_far_smaller_than_the_full_prompt(self):
        for expected, blocks in self.SUBJECTS:
            ctx = quick_ctx(blocks)
            full = lp.build_lesson_messages(ctx)
            quick = lp.build_quick_messages(ctx)
            full_len = len(json.dumps(full, ensure_ascii=False))
            quick_len = len(json.dumps(quick, ensure_ascii=False))
            self.assertLess(quick_len, full_len * 0.6,
                            "%s: quick %d vs full %d" % (expected, quick_len, full_len))
            self.assertLess(len(quick[0]["content"]), len(full[0]["content"]) * 0.5,
                            "%s: quick system %d vs full %d"
                            % (expected, len(quick[0]["content"]), len(full[0]["content"])))

    def test_payload_is_bounded_and_private(self):
        blocks = [{"id": "o%d" % i, "text": ("word %d " % i) * 40, "x": 0.1, "y": 0.1,
                   "w": 0.1, "h": 0.01} for i in range(12)]
        ctx = quick_ctx(blocks, prior={"subject": "earlier lesson",
                                       "beats": [{"id": "b1", "caption": "secret caption"}],
                                       "params": {}})
        payload = lp.quick_context_for_model(ctx)
        self.assertEqual(len(payload["blocks"]), lp._QUICK_BLOCKS_TO_MODEL)
        self.assertTrue(all(len(b["text"]) <= lp._QUICK_BLOCK_TEXT for b in payload["blocks"]))
        # Prior and crop privacy: the quick payload never carries the prior
        # lesson or geometry; the crop moves only through the authorized
        # image channel (crop_image_for_model).
        self.assertNotIn("prior", payload)
        self.assertNotIn("crop_image", payload)
        user = json.dumps(lp.build_quick_messages(ctx)[1]["content"], ensure_ascii=False)
        self.assertNotIn("secret caption", user)
        # Readable text without ink: no crop image attached at all.
        self.assertIsInstance(lp.build_quick_messages(ctx)[1]["content"], str)


class QuickStreamSubjectTest(unittest.TestCase):
    """One complete beat per representation, one model request, prefix once,
    refined before exposure, truncated suffix accepted."""

    CASES = [
        ("equation", EQUATION_BLOCKS, EQUATION_BEAT),
        ("plot", PLOT_BLOCKS, PLOT_BEAT),
        ("particles", PARTICLES_BLOCKS, PARTICLES_BEAT),
        ("stage", STAGE_BLOCKS, STAGE_BEAT),
        ("artwork", ARTWORK_BLOCKS, ARTWORK_BEAT),
        ("viewpoints", ASIDE_BLOCKS, STORYBOARD_BEAT),
        ("network", NETWORK_BLOCKS, NETWORK_BEAT),
        ("text", DEFINITION_BLOCKS, DEFINITION_BEAT),
    ]

    def test_one_valid_beat_per_representation(self):
        for kind, blocks, beat in self.CASES:
            with self.subTest(kind=kind):
                ctx = quick_ctx(blocks)
                # Truncated suffix after the complete first beat.
                text = ndjson(beat) + '\n{"id":"b2","caption":"trunc'
                client = FakeQuickClient(text)
                prefixes = []
                usage = {}
                lesson = lp.stream_lesson(client, ctx, prefixes.append, usage=usage)
                self.assertEqual(client.calls, 1)  # one model request maximum
                self.assertEqual(usage["model_requests"], 1)
                self.assertEqual(len(lesson["beats"]), 1)
                self.assertEqual(lesson["beats"][0]["id"], "b1")
                self.assertEqual(len(prefixes), 1)
                self.assertEqual(prefixes[0], lesson)
                assert_valid(self, lesson, ctx)
                self.assertNotIn("quick_fallback", usage)
                self.assertNotIn("quick_unsupported", usage)

    def test_live_osmosis_original_first_beat_is_repaired_not_stripped(self):
        record = json.loads(LIVE_OSMOSIS.read_text())
        original = copy.deepcopy(record["input"])
        first = record["input"]["beats"][0]
        ctx = lp.build_lesson_context(
            kind="circle", question="", blocks=record["sources"],
            selection={"crop": {"x": 0.1, "y": 0.2, "w": 0.6, "h": 0.05},
                       "ocr_blocks": record["sources"],
                       "verified": bool(record.get("verified_crop"))},
            flags=dict(QUICK_FLAG),
        )
        prefixes = []
        usage = {}
        client = FakeQuickClient(json.dumps(first), chunk=11)
        lesson = lp.stream_lesson(client, ctx, prefixes.append, usage=usage)
        self.assertEqual(client.calls, 1)
        self.assertEqual(prefixes, [lesson])
        self.assertNotIn("quick_fallback", usage)
        # The original file's input is untouched.
        self.assertEqual(record["input"], original)
        beat = lesson["beats"][0]
        # The unbound control was rebound to the drawing, not discarded.
        inter = beat["interaction"]
        self.assertEqual(inter["id"], "x1")
        self.assertEqual(inter["param"], "S")
        self.assertIn("direction", inter["prompt"])
        self.assertEqual([r["label"] for r in inter["readouts"]],
                         ["solute on left", "solute on right", "difference (right-left)"])
        particles = next(e for e in beat["elements"] if e["t"] == "particles")
        species = {sp["id"]: sp for sp in particles["species"]}
        self.assertEqual(species["s"]["counts"], ["2", "S"])
        self.assertEqual(species["w"]["counts"], ["11", "11"])
        flux = particles["flux"]
        self.assertIn("S", flux["expr"])
        for value, expected in ((0, -1.0), (2, 0.0), (10, 1.0)):
            ast = lc.compile_expr(flux["expr"], {"S"})["ast"]
            self.assertEqual(lc.eval_expr(ast, {"S": float(value)}), expected)
        self.assertEqual(lq.find_unbound_controls(lesson), [])
        self.assertTrue(any(e["t"] == "note" for e in beat["elements"]))
        assert_valid(self, lesson, ctx)

    def test_second_beat_line_is_ignored(self):
        ctx = quick_ctx(EQUATION_BLOCKS)
        second = dict(EQUATION_BEAT, id="b2", caption="A later beat that must be ignored.")
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(EQUATION_BEAT, second)), ctx)
        self.assertEqual([b["id"] for b in lesson["beats"]], ["b1"])

    def test_interrupted_stream_after_complete_beat_keeps_the_answer(self):
        ctx = quick_ctx(ARTWORK_BLOCKS)
        client = FakeQuickClient(ndjson(ARTWORK_BEAT) + "\n", exc=RuntimeError("cut"))
        prefixes = []
        lesson = lp.stream_lesson(client, ctx, prefixes.append)
        self.assertEqual(len(lesson["beats"]), 1)
        self.assertEqual(lesson["beats"][0]["id"], "b1")
        self.assertEqual(prefixes, [lesson])
        assert_valid(self, lesson, ctx)

    def test_beat_emitted_without_newline_or_end_and_trailing_stopped_once(self):
        ctx = quick_ctx(EQUATION_BLOCKS)
        beat_json = json.dumps(EQUATION_BEAT)
        trailing = json.dumps(dict(EQUATION_BEAT, id="b2", caption="Trailing record."))
        prefixes = []
        seen = {}

        class ProbeClient:
            last_usage = {"prompt_tokens": 4, "completion_tokens": 5, "total_tokens": 9}

            def stream_json(self, messages, on_delta):
                on_delta(beat_json)  # no newline, no stream end
                seen["exposed_after_beat"] = len(prefixes)
                outcomes = []
                for _ in range(2):
                    try:
                        on_delta(trailing)
                    except lp._QuickStreamStop:
                        outcomes.append("stopped")
                    else:
                        outcomes.append("ignored")
                seen["trailing"] = outcomes
                return beat_json + "\n" + trailing

        usage = {}
        lesson = lp.stream_lesson(ProbeClient(), ctx, prefixes.append, usage=usage)
        self.assertEqual(seen["exposed_after_beat"], 1)
        self.assertEqual(seen["trailing"], ["stopped", "ignored"])
        self.assertEqual([b["id"] for b in lesson["beats"]], ["b1"])
        self.assertEqual(len(prefixes), 1)
        self.assertEqual(usage.get("total_tokens"), 9)
        self.assertNotIn("quick_fallback", usage)

    def test_trailing_record_in_same_delta_is_never_consumed(self):
        ctx = quick_ctx(EQUATION_BLOCKS)
        trailing = dict(EQUATION_BEAT, id="b2", caption="Trailing record.")
        text = json.dumps(EQUATION_BEAT) + "\n" + json.dumps(trailing)
        prefixes = []
        lesson = lp.stream_lesson(FakeQuickClient(text, chunk=len(text)), ctx, prefixes.append)
        self.assertEqual([b["id"] for b in lesson["beats"]], ["b1"])
        self.assertEqual(len(prefixes), 1)
        assert_valid(self, lesson, ctx)


class QuickFallbackTest(unittest.TestCase):
    def test_nothing_complete_fails_grounded_without_a_drawing(self):
        ctx = quick_ctx(ARTWORK_BLOCKS)
        text = '{"id":"b1","caption":"truncated artwork'  # cut inside the record
        usage = {}
        prefixes = []
        lesson = lp.stream_lesson(FakeQuickClient(text), ctx, prefixes.append, usage=usage)
        self.assertEqual(usage["model_requests"], 1)
        self.assertTrue(usage.get("quick_fallback"))
        self.assertEqual(len(lesson["beats"]), 1)
        self.assertTrue(element_kinds(lesson) <= {"text", "note"})
        assert_valid(self, lesson, ctx)
        self.assertEqual(prefixes, [lesson])  # prefix only when safe

    def test_guessed_lone_box_earns_no_credit(self):
        ctx = quick_ctx(PARTICLES_BLOCKS)
        beat = {
            "id": "b1", "caption": "A box about osmosis.", "basis": "source",
            "sources": ["o1"],
            "elements": [{"t": "node", "id": "n1", "label": "osmosis", "shape": "box"}],
        }
        usage = {}
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(beat)), ctx, usage=usage)
        self.assertTrue(usage.get("quick_fallback"))
        self.assertTrue(element_kinds(lesson) <= {"text", "note"})

    def test_transport_failure_before_any_beat_fails_grounded(self):
        ctx = quick_ctx(PLOT_BLOCKS)
        usage = {}
        lesson = lp.stream_lesson(FakeQuickClient("", exc=RuntimeError("down")), ctx, usage=usage)
        self.assertTrue(usage.get("quick_fallback"))
        self.assertEqual(usage.get("total_tokens"), 240)  # real usage preserved
        self.assertEqual(len(lesson["beats"]), 1)
        self.assertTrue(element_kinds(lesson) <= {"text", "note"})

    def test_illustration_hint_redirects_to_safe_vector_not_discarded(self):
        ctx = quick_ctx(UNSUPPORTED_BLOCKS)
        self.assertEqual(lp._quick_representation_spec(ctx)["kind"], "artwork")
        client = FakeQuickClient(ndjson(ARTWORK_BEAT))
        usage = {}
        lesson = lp.stream_lesson(client, ctx, usage=usage)
        self.assertEqual(client.calls, 1)
        self.assertEqual(usage["model_requests"], 1)
        self.assertNotIn("quick_unsupported", usage)
        self.assertIn('"t":"artwork"', client.messages[0]["content"])
        self.assertNotIn('"t":"illustration"', client.messages[0]["content"])
        self.assertIn("artwork", element_kinds(lesson))
        assert_valid(self, lesson, ctx)

    def test_raster_element_is_blocked_before_exposure(self):
        ctx = quick_ctx(UNSUPPORTED_BLOCKS)
        usage = {}
        prefixes = []
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(RASTER_BEAT)), ctx,
                                  prefixes.append, usage=usage)
        self.assertTrue(usage.get("quick_fallback"))
        self.assertTrue(element_kinds(lesson) <= {"text", "note"})
        self.assertNotIn("illustration", element_kinds(lesson))
        self.assertNotIn("src", json.dumps(lesson))
        assert_valid(self, lesson, ctx)

    def test_raster_element_with_src_is_blocked_even_in_artwork_topic(self):
        ctx = quick_ctx(ARTWORK_BLOCKS)
        beat = json.loads(json.dumps(ARTWORK_BEAT))
        beat["elements"][0]["src"] = "data:image/png;base64,AAAA"
        usage = {}
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(beat)), ctx, usage=usage)
        self.assertTrue(usage.get("quick_fallback"))
        self.assertNotIn("data:image", json.dumps(lesson))


class QuickControlTest(unittest.TestCase):
    def test_readout_only_control_is_rejected_drawing_kept(self):
        ctx = quick_ctx(PLOT_BLOCKS)
        beat = json.loads(json.dumps(PLOT_BEAT))
        # The drag only feeds its own readout: no element uses the param.
        beat["elements"][0]["points"] = [{"x": "1", "y": "1", "label": "fixed"}]
        usage = {}
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(beat)), ctx, usage=usage)
        self.assertNotIn("quick_fallback", usage)
        exposed = lesson["beats"][0]
        self.assertNotIn("interaction", exposed)  # the purported control is gone
        self.assertEqual(exposed["elements"][0]["t"], "plot")  # the drawing stays
        assert_valid(self, lesson, ctx)

    def test_bound_control_is_preserved(self):
        ctx = quick_ctx(PLOT_BLOCKS)
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(PLOT_BEAT)), ctx)
        inter = lesson["beats"][0]["interaction"]
        self.assertEqual(inter["id"], "x1")
        self.assertEqual(inter["param"], "p")
        assert_valid(self, lesson, ctx)

    def test_illegal_drag_start_is_stripped_not_shown(self):
        ctx = quick_ctx(PLOT_BLOCKS)
        beat = json.loads(json.dumps(PLOT_BEAT))
        beat["interaction"]["start"] = 99  # outside min..max
        lesson = lp.stream_lesson(FakeQuickClient(ndjson(beat)), ctx)
        self.assertNotIn("interaction", lesson["beats"][0])
        assert_valid(self, lesson, ctx)


class QuickOfflineTest(unittest.TestCase):
    OFFLINE_CASES = [
        ("partition", PARTITION_BLOCKS),
        ("sequence", None),  # built below: numbered steps
        ("viewpoints", ASIDE_BLOCKS),
        ("plot", PLOT_BLOCKS),
        ("equation", EQUATION_BLOCKS),
        ("text", DEFINITION_BLOCKS),
    ]

    SEQUENCE_BLOCKS = [
        {"id": "o1", "text": "1. Compare the two ends", "x": 0.1, "y": 0.3, "w": 0.3, "h": 0.02},
        {"id": "o2", "text": "2. Discard the lighter half", "x": 0.1, "y": 0.35, "w": 0.3, "h": 0.02},
        {"id": "o3", "text": "3. Repeat until one remains", "x": 0.1, "y": 0.4, "w": 0.3, "h": 0.02},
    ]

    def test_offline_quick_is_local_and_single_beat(self):
        for kind, blocks in self.OFFLINE_CASES:
            if kind == "sequence":
                blocks = self.SEQUENCE_BLOCKS
            with self.subTest(kind=kind):
                ctx = quick_ctx(blocks)
                usage = {}
                prefixes = []
                lesson = lp.stream_lesson(None, ctx, prefixes.append, usage=usage)
                self.assertEqual(usage["model_requests"], 0)  # no model, no network
                self.assertEqual(len(lesson["beats"]), 1)
                self.assertEqual(prefixes, [lesson])
                assert_valid(self, lesson, ctx)
                self.assertNotIn("quick_fallback", usage)
                self.assertNotIn("quick_unsupported", usage)

    def test_crop_only_selection_attaches_the_authorized_crop(self):
        ctx = crop_only_ctx()
        messages = lp.build_quick_messages(ctx)
        self.assertIsInstance(messages[1]["content"], list)
        self.assertEqual(messages[1]["content"][1]["image_url"]["url"], CROP_IMAGE)
        client = FakeQuickClient(ndjson(CROP_ONLY_BEAT))
        usage = {}
        lesson = lp.stream_lesson(client, ctx, usage=usage)
        self.assertEqual(client.calls, 1)
        self.assertEqual(len(lesson["beats"]), 1)
        self.assertEqual(lesson["beats"][0]["id"], "b1")
        assert_valid(self, lesson, ctx)

    def test_local_failure_never_quotes_question_as_source(self):
        question = "Why does osmosis move water uphill?"
        ctx = crop_only_ctx(question=question)
        usage = {}
        lesson = lp.stream_lesson(FakeQuickClient("", exc=RuntimeError("down")), ctx, usage=usage)
        self.assertTrue(usage.get("quick_fallback"))
        blob = json.dumps(lesson)
        self.assertNotIn("osmosis move water uphill", blob)
        self.assertNotIn(question, blob)
        self.assertIn("Circle it again", blob)
        self.assertEqual(lesson["beats"][0]["basis"], "background")
        self.assertEqual(lesson["beats"][0].get("sources") or [], [])
        assert_valid(self, lesson, ctx)

    def test_offline_missing_data_returns_explicit_retry(self):
        ctx = crop_only_ctx(question="What is this diagram showing?")
        lesson = lp.stream_lesson(None, ctx)
        blob = json.dumps(lesson)
        self.assertNotIn("What is this diagram showing?", blob)
        self.assertIn("Circle it again", blob)
        self.assertEqual(lesson["beats"][0]["basis"], "background")
        assert_valid(self, lesson, ctx)

    def test_multi_block_text_never_labeled_as_one_source(self):
        ctx = quick_ctx(NETWORK_BLOCKS)
        lesson = lp.stream_lesson(None, ctx)
        first_text = NETWORK_BLOCKS[0]["text"]
        second_text = NETWORK_BLOCKS[1]["text"]
        for beat in lesson["beats"]:
            for elem in beat.get("elements") or []:
                text = elem.get("text") if isinstance(elem, dict) else None
                if not isinstance(text, str):
                    continue
                if first_text in text and second_text in text:
                    self.assertIn("o2", beat.get("sources") or [], beat)
                if second_text in text:
                    self.assertIn("o2", beat.get("sources") or [], beat)
        # Grounded fallback quotes only the first block with its own id.
        usage = {}
        fallback = lp.stream_lesson(FakeQuickClient("", exc=RuntimeError("x")), ctx, usage=usage)
        blob = json.dumps(fallback)
        self.assertNotIn(second_text, blob)
        self.assertEqual(fallback["beats"][0]["sources"], ["o1"])
        assert_valid(self, fallback, ctx)

    def test_local_lesson_sequence_cites_all_blocks_it_quotes(self):
        ctx = quick_ctx(self.SEQUENCE_BLOCKS)
        lesson = lp.stream_lesson(None, ctx)
        opening = lesson["beats"][0]
        self.assertEqual(set(opening["sources"]), {"o1", "o2", "o3"})
        assert_valid(self, lesson, ctx)

    def test_local_unsupported_request_is_honest_not_cheerful(self):
        ctx = quick_ctx(UNSUPPORTED_BLOCKS)
        lesson = lp.stream_lesson(None, ctx)
        blob = json.dumps(lesson).lower()
        self.assertNotIn("whole idea", blob)
        self.assertNotIn("here's what you circled", blob)
        self.assertEqual(lesson["beats"][0]["sources"], ["o1"])
        self.assertTrue(all(b["basis"] in ("source", "illustration") for b in lesson["beats"]))
        chk = lc.validate_lesson(lesson, source_ids=["o1"], verified_crop=True)
        self.assertTrue(chk["ok"], chk["errors"])

    def test_local_lesson_never_quotes_question_or_drops_blocks(self):
        blocks = [{"id": "o1", "text": "Alpha statement.", "x": 0.1, "y": 0.3, "w": 0.3, "h": 0.02},
                  {"id": "o2", "text": "Beta statement.", "x": 0.1, "y": 0.35, "w": 0.3, "h": 0.02}]
        ctx = quick_ctx(blocks, question="Why is the sky blue?")
        lesson = lp.stream_lesson(None, ctx)
        for beat in lesson["beats"]:
            self.assertNotIn("sky blue", beat.get("caption") or "")
            for elem in beat.get("elements") or []:
                self.assertNotIn("sky blue", elem.get("text") or "")
        no_blocks = lp.stream_lesson(None, lp.build_lesson_context(flags={"quick_explain": True},
            kind="circle", question="Why is the sky blue?", blocks=[],
            selection={"crop": {"x": 0.3, "y": 0.3, "w": 0.2, "h": 0.2},
                       "ocr_blocks": [], "verified": True, "prompt": ""}))
        self.assertNotIn("sky blue", json.dumps(no_blocks))
        self.assertIn("Circle it again", json.dumps(no_blocks))


class QuickRefineGateTest(unittest.TestCase):
    def test_refiner_exception_propagates_not_hidden(self):
        original = lq.refine_quick_lesson

        def boom(lesson, ctx):
            raise RuntimeError("refiner bug")

        lq.refine_quick_lesson = boom
        try:
            ctx = quick_ctx(EQUATION_BLOCKS)
            with self.assertRaises(RuntimeError) as raised:
                lp.stream_lesson(FakeQuickClient(ndjson(EQUATION_BEAT)), ctx)
            self.assertIn("refiner bug", str(raised.exception))
        finally:
            lq.refine_quick_lesson = original

    def test_on_prefix_callback_exception_propagates_not_hidden(self):
        ctx = quick_ctx(EQUATION_BLOCKS)

        def bad_prefix(lesson):
            raise ValueError("callback bug")

        with self.assertRaises(ValueError):
            lp.stream_lesson(FakeQuickClient(ndjson(EQUATION_BEAT)), ctx, bad_prefix)

    def test_broken_refiner_does_not_expose_misleading_lesson(self):
        original = lq.refine_quick_lesson

        def broken(lesson, ctx):
            return {"v": 2, "beats": []}

        lq.refine_quick_lesson = broken
        try:
            ctx = quick_ctx(EQUATION_BLOCKS)
            with self.assertRaises(lp.LessonPlanError) as raised:
                lp.stream_lesson(FakeQuickClient(ndjson(EQUATION_BEAT)), ctx)
            self.assertEqual(raised.exception.code, "QUICK_INVALID")
        finally:
            lq.refine_quick_lesson = original

    def test_cancellation_propagates_and_keeps_real_usage(self):
        ctx = quick_ctx(PLOT_BLOCKS)
        client = FakeQuickClient('{"id":"b1","caption":"trunc', exc=KeyboardInterrupt("cancel"))
        usage = {}
        with self.assertRaises(KeyboardInterrupt):
            lp.stream_lesson(client, ctx, usage=usage)
        self.assertEqual(usage["model_requests"], 1)
        self.assertEqual(usage.get("total_tokens"), 240)
        self.assertNotIn("quick_fallback", usage)

    def test_grounded_answer_still_refined_and_validated(self):
        ctx = quick_ctx(PLOT_BLOCKS)
        lesson = lp.stream_lesson(FakeQuickClient("not json"), ctx)
        assert_valid(self, lesson, ctx)
        self.assertTrue(element_kinds(lesson) <= {"text", "note"})


class QuickSourceIntegrityTest(unittest.TestCase):
    def test_storyboard_quotes_must_occur_in_cited_source(self):
        record = json.loads((Path(__file__).parent / "render-review/v2-showcase/live_globe.json").read_text())
        ctx = quick_ctx(record["sources"])
        beat = record["input"]["beats"][0]
        panels = beat["elements"][0]["panels"]
        panels[0]["quote"] = "an aside lets an actor"
        panels[1]["quote"] = "I will hide a map in the tower."
        out = lp.stream_lesson(FakeQuickClient(ndjson(beat)), ctx)
        result = out["beats"][0]["elements"][0]["panels"]
        self.assertEqual(result[0]["quote"], panels[0]["quote"])
        self.assertNotIn("quote", result[1])
        self.assertEqual(result[1]["speech"], panels[1]["speech"])

    def test_malformed_elements_cannot_interrupt_stream_fallback(self):
        ctx = quick_ctx(EQUATION_BLOCKS)
        for invalid in (False, 3, None, {"t": "text"}):
            with self.subTest(invalid=invalid):
                usage = {}
                beat = dict(EQUATION_BEAT, elements=invalid)
                lesson = lp.stream_lesson(FakeQuickClient(ndjson(beat)), ctx, usage=usage)
                self.assertTrue(usage["quick_fallback"])
                assert_valid(self, lesson, ctx)


if __name__ == "__main__":
    unittest.main()
