"""Offline deterministic tests for the Quick Explain volcano cutaway
prototype (lesson_cutaway.py, Hypothesis G).

No model, no network, no browser: every check is local and stable.  Run:
    python3 -m unittest -q test_lesson_cutaway
"""
import json
import unittest

import lesson_contract
import lesson_cutaway as cut
import lesson_planner

# ---------------------------------------------------------------------------
# Fixtures (built through the real planner context builder so blocks and
# selections are exactly what production would pass in).
# ---------------------------------------------------------------------------

PAGE_BLOCKS = [
    {"id": "o1", "text": "Beneath the volcano, a magma chamber feeds the central "
                         "conduit that rises to the summit crater.",
     "x": 0.2, "y": 0.3, "w": 0.56, "h": 0.03},
    {"id": "o2", "text": "Rising gas eventually drives ash out of the summit plume.",
     "x": 0.22, "y": 0.35, "w": 0.5, "h": 0.03},
]
CROP_FULL = [
    {"id": "o1", "text": "a magma chamber connected to the summit crater by a "
                         "central conduit", "x": 0.2, "y": 0.29, "w": 0.5, "h": 0.04},
]
CROP_CONDUIT = [
    {"id": "o1", "text": "central conduit", "x": 0.25, "y": 0.295, "w": 0.12, "h": 0.02},
]
CROP_CHAMBER = [
    {"id": "o1", "text": "magma chamber", "x": 0.21, "y": 0.295, "w": 0.1, "h": 0.02},
]
CROP_CRATER = [
    {"id": "o1", "text": "the summit crater", "x": 0.3, "y": 0.295, "w": 0.14, "h": 0.02},
]


def make_ctx(question="", crop=CROP_FULL, blocks=PAGE_BLOCKS, kind="circle",
             flags=None, followup=False, verified=True):
    return lesson_planner.build_lesson_context(
        kind=kind, question=question, blocks=blocks,
        selection={"crop": {"x": 0.2, "y": 0.28, "w": 0.55, "h": 0.12},
                   "ocr_blocks": [dict(b) for b in crop],
                   "verified": verified},
        flags=dict(flags or {}), followup=followup,
    )


def artwork_of(record):
    beat = record["input"]["beats"][0]
    arts = [e for e in beat["elements"] if e.get("t") == "artwork"]
    assert len(arts) == 1
    return arts[0]


def shape_by_id(art, sid):
    for sh in art["shapes"]:
        if sh["id"] == sid:
            return sh
    raise AssertionError("missing shape %s" % sid)


def path_bbox(d):
    """Bbox of the builder's M/L-only path strings (deterministic format)."""
    import re as _re
    nums = [float(n) for n in _re.findall(r"-?\d+(?:\.\d+)?", d)]
    xs, ys = nums[0::2], nums[1::2]
    return min(xs), min(ys), max(xs), max(ys)


def point_in_shape(sh, x, y):
    if sh["kind"] in ("circle", "ellipse"):
        return (abs(x - sh["cx"]) <= sh.get("r", sh.get("rx", 0)) + 1e-6 and
                abs(y - sh["cy"]) <= sh.get("r", sh.get("ry", 0)) + 1e-6)
    if sh["kind"] == "path":
        bx0, by0, bx1, by1 = path_bbox(sh["d"])
        return bx0 <= x <= bx1 and by0 <= y <= by1
    raise AssertionError("unexpected kind %s" % sh["kind"])


# ---------------------------------------------------------------------------
# Contract validity
# ---------------------------------------------------------------------------

class TestContractValidity(unittest.TestCase):
    def test_valid_complete_one_beat_lesson(self):
        rec = cut.build_cutaway_lesson(make_ctx("What is the central conduit?"))
        self.assertIsNotNone(rec)
        lesson = rec["input"]
        self.assertEqual(len(lesson["beats"]), 1)
        chk = lesson_contract.validate_lesson(
            lesson, source_ids=rec["source_ids"], verified_crop=rec["verified_crop"])
        self.assertTrue(chk["ok"], chk["errors"])
        self.assertTrue(chk["complete"])

    def test_valid_as_streamed_update_envelope(self):
        rec = cut.build_cutaway_lesson(make_ctx("What is the central conduit?"))
        update = {"v": 2, "request_id": "r1", "lesson_id": "l1", "rev": 1,
                  "phase": "complete", "final": True, "lesson": rec["input"]}
        chk = lesson_contract.validate_lesson_update(
            update, source_ids=rec["source_ids"], verified_crop=rec["verified_crop"])
        self.assertTrue(chk["ok"], chk["errors"])

    def test_one_picture_one_sentence_no_controls(self):
        beat = cut.build_cutaway_lesson(make_ctx("What is the central conduit?"))["input"]["beats"][0]
        for banned in ("interaction", "predict", "aha"):
            self.assertNotIn(banned, beat)
        self.assertNotIn("expandable", cut.build_cutaway_lesson(make_ctx())["input"])
        # Exactly one element, and it is the artwork.
        self.assertEqual(len(beat["elements"]), 1)
        self.assertEqual(beat["elements"][0]["t"], "artwork")
        # One caption; every term matches a caption word (no chip badges).
        caption = beat["caption"]
        for term in beat["terms"]:
            self.assertIn(term["word"].lower(), caption.lower())

    def test_respects_existing_source_ids(self):
        blocks = [
            {"id": "s9", "text": "The magma chamber feeds the conduit to the crater.",
             "x": 0.1, "y": 0.4, "w": 0.5, "h": 0.02},
            {"id": "s4", "text": "Ash rises high above the summit.",
             "x": 0.1, "y": 0.44, "w": 0.3, "h": 0.02},
        ]
        # The authorized crop is the s9 sentence, cropped mid-block.
        crop = [{"id": "s9", "text": "magma chamber feeds the conduit to the crater",
                 "x": 0.12, "y": 0.4, "w": 0.4, "h": 0.02}]
        rec = cut.build_cutaway_lesson(make_ctx("What is the conduit?", crop=crop, blocks=blocks))
        self.assertEqual(rec["source_ids"], ["s9"])
        self.assertEqual([s["id"] for s in rec["sources"]], ["s9"])
        beat = rec["input"]["beats"][0]
        self.assertEqual(set(beat["sources"]), {"s9"})
        self.assertEqual(rec["input"]["anchor"], "s9")

    def test_schematic_distinguished_from_measured(self):
        rec = cut.build_cutaway_lesson(make_ctx("What is the central conduit?"))
        claims = rec["input"]["claims"]
        self.assertTrue(any(c["basis"] == "illustration" and "not measured" in c["text"]
                            for c in claims))
        # The source claim only exists when the crop itself relates the parts.
        self.assertTrue(any(c["basis"] == "source" for c in claims))
        bare = cut.build_cutaway_lesson(make_ctx("", crop=CROP_CONDUIT))
        self.assertFalse(any(c["basis"] == "source" for c in bare["input"]["claims"]))
        self.assertEqual(bare["input"]["beats"][0]["basis"], "background")

    def test_shape_budget(self):
        art = artwork_of(cut.build_cutaway_lesson(make_ctx()))
        self.assertLessEqual(len(art["shapes"]), cut.MAX_SHAPES)
        self.assertEqual(len(art["shapes"]), 23)


# ---------------------------------------------------------------------------
# Landmarks: pins on drawn features, one continuous passage
# ---------------------------------------------------------------------------

class TestLandmarks(unittest.TestCase):
    def test_region_pins_at_exact_landmark_coordinates(self):
        art = artwork_of(cut.build_cutaway_lesson(make_ctx()))
        for reg in art["regions"]:
            lx, ly = cut.LANDMARKS[reg["id"]]
            self.assertAlmostEqual(reg["x"], lx / cut.ART_W, places=3)
            self.assertAlmostEqual(reg["y"], ly / cut.ART_H, places=3)

    def test_pins_land_on_drawn_features_no_floating_pins(self):
        art = artwork_of(cut.build_cutaway_lesson(make_ctx()))
        feature = {"chamber": ("sh_chamber_mid", "sh_chamber_out"),
                   "conduit": ("sh_conduit_core", "sh_conduit_out"),
                   "crater": ("sh_crater",)}
        for reg in art["regions"]:
            lx, ly = cut.LANDMARKS[reg["id"]]
            for sid in feature[reg["id"]]:
                self.assertTrue(point_in_shape(shape_by_id(art, sid), lx, ly),
                                "pin %s not on %s" % (reg["id"], sid))

    def test_passage_is_one_continuous_geometry(self):
        art = artwork_of(cut.build_cutaway_lesson(make_ctx()))
        core = shape_by_id(art, "sh_conduit_core")
        wall = shape_by_id(art, "sh_conduit_out")
        # Shared construction: identical landmark line, core inside walls.
        cx0, cy0, cx1, cy1 = path_bbox(core["d"])
        wx0, wy0, wx1, wy1 = path_bbox(wall["d"])
        self.assertLessEqual(wx0, cx0 + 0.01)
        self.assertGreaterEqual(wx1, cx1 - 0.01)
        chx, chy = cut.LANDMARKS["chamber"]
        crx, cry = cut.LANDMARKS["crater"]
        chamber_top = chy - shape_by_id(art, "sh_chamber_out")["ry"]
        # Conduit starts inside the chamber and ends inside the crater mouth.
        self.assertGreaterEqual(cy1, chamber_top - 2.0)
        self.assertLessEqual(cy0, cry + shape_by_id(art, "sh_crater")["ry"] + 1.0)
        # Everything on one vertical axis: traceable at a glance.
        for key in ("chamber", "conduit", "crater"):
            self.assertAlmostEqual(cut.LANDMARKS[key][0], 200.0, places=6)

    def test_flow_anchors_follow_the_landmarks(self):
        art = artwork_of(cut.build_cutaway_lesson(make_ctx()))
        flows = art["flows"]
        self.assertEqual([(f["from"], f["to"]) for f in flows],
                         [("chamber", "conduit"), ("conduit", "crater")])
        ids = {r["id"] for r in art["regions"]}
        for f in flows:
            self.assertIn(f["from"], ids)
            self.assertIn(f["to"], ids)

    def test_focus_leads_region_order_and_terms(self):
        for question, crop, want in (
                ("What is the central conduit?", CROP_FULL, "conduit"),
                ("Where is the magma chamber?", CROP_FULL, "chamber"),
                ("What is the crater?", CROP_FULL, "crater")):
            rec = cut.build_cutaway_lesson(make_ctx(question, crop=crop))
            art = artwork_of(rec)
            beat = rec["input"]["beats"][0]
            self.assertEqual(art["regions"][0]["id"], want)
            self.assertEqual(beat["terms"][0]["word"],
                             "magma chamber" if want == "chamber" else want)

    def test_highlight_follows_selection_exactly(self):
        conduit = shape_by_id(artwork_of(cut.build_cutaway_lesson(
            make_ctx("What is the central conduit?"))), "sh_conduit_core")
        chamber = shape_by_id(artwork_of(cut.build_cutaway_lesson(
            make_ctx("Where is the magma chamber?"))), "sh_conduit_core")
        crater = shape_by_id(artwork_of(cut.build_cutaway_lesson(
            make_ctx("What is the crater?"))), "sh_conduit_core")
        self.assertEqual(conduit["opacity"], 1.0)
        self.assertEqual(chamber["opacity"], 0.8)
        self.assertEqual(crater["opacity"], 0.9)
        core = shape_by_id(artwork_of(cut.build_cutaway_lesson(
            make_ctx("Where is the magma chamber?"))), "sh_chamber_core")
        self.assertEqual(core["opacity"], 1.0)

    def test_no_fake_thresholds_or_parameter_expressions(self):
        art = artwork_of(cut.build_cutaway_lesson(make_ctx()))
        for sh in art["shapes"]:
            for field in ("opacity", "dx", "dy", "rotate", "scale", "when"):
                if field in sh:
                    self.assertIsInstance(sh[field], (int, float),
                                           "%s on %s must be static" % (field, sh["id"]))
        beat = cut.build_cutaway_lesson(make_ctx())["input"]["beats"][0]
        self.assertNotIn("aha", beat)


# ---------------------------------------------------------------------------
# Semantic gate: positives build, negatives stand aside
# ---------------------------------------------------------------------------

class TestSemanticGate(unittest.TestCase):
    def test_positive_cases(self):
        cases = [
            ("typed question, term named", make_ctx("What is the central conduit?"), "conduit"),
            ("typed question, chamber", make_ctx("Where is the magma chamber?"), "chamber"),
            ("typed question, crater", make_ctx("What is the crater?"), "crater"),
            ("bare circle on the phrase", make_ctx("", crop=CROP_CONDUIT), "conduit"),
            ("bare circle on chamber", make_ctx("", crop=CROP_CHAMBER), "chamber"),
            ("bare circle on crater", make_ctx("", crop=CROP_CRATER), "crater"),
            ("whole clause circled", make_ctx(""), "passage"),
            ("generic parts question", make_ctx("What are the parts inside a volcano?"), "passage"),
            ("cross-section request", make_ctx("Show me a cross-section of a volcano."), "passage"),
            ("what is this", make_ctx("what is this?", crop=CROP_CONDUIT), "conduit"),
        ]
        for name, ctx, want in cases:
            focus, reason = cut.classify_cutaway_request(ctx)
            self.assertEqual((focus, reason), (want, "ok"), name)
            self.assertIsNotNone(cut.build_cutaway_lesson(ctx), name)

    def test_negative_cases_return_none_with_reason(self):
        cases = [
            ("unrelated subject and page",
             make_ctx("How does photosynthesis work?",
                      crop=[{"id": "o1", "text": "Chloroplasts turn light into sugar.",
                             "x": 0.2, "y": 0.3, "w": 0.4, "h": 0.02}]),
             "no-volcano-context"),
            ("history hijack attempt",
             make_ctx("Pompeii was destroyed by a volcano - who excavated it?"),
             "no-anatomy-intent"),
            ("tell me about volcanoes (no identification)",
             make_ctx("Tell me about volcanoes."), "no-anatomy-intent"),
            ("quantitative depth",
             make_ctx("How deep is the magma chamber in km?"), "quantitative"),
            ("quantitative temperature",
             make_ctx("What temperature is the conduit?"), "quantitative"),
            ("pressure question",
             make_ctx("At what pressure does the conduit fail?"), "pressure"),
            ("pressure wording",
             make_ctx("What does chamber pressure do to the conduit?"), "pressure"),
            ("mechanism why",
             make_ctx("Why do volcanoes erupt?"), "mechanism-or-depth"),
            ("mechanism how does",
             make_ctx("How does magma reach the crater?"), "mechanism-or-depth"),
            ("deeper request",
             make_ctx("Explain the conduit in depth."), "mechanism-or-depth"),
            ("unsupported landmark (side vent)",
             make_ctx("What is a side vent?"), "unsupported-landmark"),
            ("unsupported landmark circled",
             make_ctx("", crop=[{"id": "o1", "text": "side vent",
                                 "x": 0.2, "y": 0.3, "w": 0.1, "h": 0.02}]),
             "unsupported-landmark"),
            ("user ink on the page",
             make_ctx("", flags={"has_user_ink": True}), "user-ink"),
            ("followup kind",
             make_ctx("What is the conduit?", kind="followup", followup=True), "followup"),
            ("no source text at all",
             make_ctx("What is a conduit?", blocks=[], crop=[]), "no-source-text"),
            ("not a context",
             None, "invalid-context"),
            ("caldera only (a landmark this prototype does not draw)",
             make_ctx("What is a caldera?",
                      crop=[{"id": "o1", "text": "the caldera",
                             "x": 0.2, "y": 0.3, "w": 0.1, "h": 0.02}]),
             "unsupported-landmark"),
        ]
        for name, ctx, want in cases:
            focus, reason = cut.classify_cutaway_request(ctx)
            self.assertEqual((focus, reason), (None, want), name)
            self.assertIn(reason, cut.REJECT_REASONS)
            if ctx is not None:
                self.assertIsNone(cut.build_cutaway_lesson(ctx), name)

    def test_off_topic_typed_question_with_volcano_crop_stands_aside(self):
        # The reader circled a landmark but typed a different question:
        # the circle never hijacks an unrelated ask.
        ctx = make_ctx("What is the capital of France?")
        self.assertEqual(cut.classify_cutaway_request(ctx), (None, "no-anatomy-intent"))
        self.assertIsNone(cut.build_cutaway_lesson(ctx))


# ---------------------------------------------------------------------------
# Size + determinism
# ---------------------------------------------------------------------------

class TestReprSizeAndDeterminism(unittest.TestCase):
    def test_compact_repr_within_quick_geometry_budget(self):
        # The builder is local and spends zero model tokens, but the record
        # still has to stay a small single beat: under 4.5 KB compact JSON
        # (the quick artwork path's whole geometry budget is 600 tokens).
        rec = cut.build_cutaway_lesson(make_ctx("What is the central conduit?"))
        compact = json.dumps(rec, separators=(",", ":"))
        self.assertLessEqual(len(compact), 4500)

    def test_deterministic_output(self):
        ctx = make_ctx("What is the central conduit?")
        a = json.dumps(cut.build_cutaway_lesson(ctx), sort_keys=True)
        b = json.dumps(cut.build_cutaway_lesson(ctx), sort_keys=True)
        self.assertEqual(a, b)
        self.assertEqual(json.loads(a)["input"]["subject"], cut.SUBJECT)


if __name__ == "__main__":
    unittest.main()
