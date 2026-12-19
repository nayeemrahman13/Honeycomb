"""Tests for Ask Honeycomb: one question -> one grounded explanation."""
import unittest

import ask
import svg_lint

ESSAY_1 = [
    "Most of the machinery in a modern kitchen is invisible. You tap a thermostat or flip a wall switch and a room warms, a pan heats in seconds, or a sink clears a plate of scraps. Behind each convenience sits an elegant physical mechanism: a phase-change loop, an induced eddy current, a blunt centrifugal impeller, or a wave cancelling its twin.",
    "A heat pump is a reversible thermal loop rather than a furnace. A four-way reversing valve chooses the direction of refrigerant flow. In heating mode, cold liquid refrigerant evaporates in the outdoor coil, absorbing ambient heat even in winter because it boils below outdoor air temperature. A compressor raises the vapor’s pressure and temperature, and it condenses indoors to release heat. Flip the valve to cooling mode in summer and the loop reverses, pulling indoor heat outside.",
    "An induction cooktop hides a spiral copper coil beneath a cool glass-ceramic top. High-frequency alternating current drives the coil, generating a rapidly oscillating magnetic field that passes straight through the glass and induces circular eddy currents directly inside ferromagnetic steel or cast-iron cookware. Electrical resistance inside the pan itself converts those currents into heat while the glass stays comparatively cool.",
    "A garbage disposal has no sharp blades. Inside the cutaway chamber, an electric motor spins a high-torque turntable fitted with two blunt swivel impellers. Centrifugal force flings food scraps outward against a stationary slotted shredder ring, pulverizing waste into fine particles while cold water flushes the slurry down the drain. Torque and the shredder ring—never knife blades—do the work.",
    "Quiet kitchen range hoods and noise-cancelling headphones rely on active wave interference. A reference microphone samples incoming low-frequency hum and a digital signal processor synthesizes a phase-inverted anti-noise wave shifted by 180 degrees. When the original wave and the 180-degree inverted wave superpose, their peaks and troughs cancel destructively, dropping steady fan drone dramatically.",
]
ESSAY_2 = [
    "Nature is full of systems that look frozen in place. A hibernating ground squirrel appears lifeless in its burrow, and the Moon presents the exact same cratered face to Earth every night. Both states are actually maintained by tightly coupled energy and torque mechanisms.",
    "A ground squirrel hibernates through distinct physiological states. During active euthermia its body temperature stays near 37°C, heart rate beats around 300 bpm, and metabolism runs at 100%. Entering hibernation cools the animal into deep torpor: body temperature drops to 4°C, heart rate slows to 5 bpm, and metabolism plunges to 2%, conserving 90% of winter energy. Every one to two weeks, an interbout arousal rewarms the squirrel back to 37°C before torpor resumes.",
    "Tidal locking arises from a gravitational gradient across an orbiting body. Earth’s gravity raises two tidal bulges on the Moon. When a satellite spins faster than it orbits, internal friction carries the near bulge slightly ahead of the Earth–Moon line. Planet gravity pulls back on that offset bulge, exerting a restoring torque that slows rotation until the spin period equals the orbital period in a 1:1 synchronous lock.",
    "Arctic seabirds and whales conserve core warmth using countercurrent heat exchange. Warm arterial blood traveling toward cold flippers or feet flows directly alongside chilled venous blood returning toward the torso. Heat conducts continuously across the vessel walls from artery to vein, pre-warming returning blood and minimizing thermal loss to icy water.",
]
ESSAY_3 = [
    "Modern deep learning and classical statistics share a core challenge: deciding how to weight evidence without leaking the wrong information. Causal self-attention enforces temporal boundaries in neural networks, while stratification guards against confounding variables in observational data.",
    "Causal masked self-attention projects every input token into Query, Key, and Value vectors. Scaled dot-product similarity Q·Kᵀ / √d_k scores how strongly each token attends to every other token. An upper-triangular mask adds negative infinity to all future positions so token t can never peek ahead. Softmax turns masked logits into probability weights, and a weighted sum of Value vectors produces the contextual output.",
    "Simpson’s Paradox occurs when a trend present in separate subgroups reverses once the subgroups are pooled. Suppose Hospital A shows a lower overall survival rate than Hospital B. Stratifying by severity reveals Hospital A admits 80% critical cases while B admits mostly mild cases—and Hospital A actually achieves higher survival within both the mild cohort and the critical cohort.",
    "The KV-cache makes autoregressive transformer decoding fast. During prefill, all prompt tokens pass through attention layers in parallel and their Key and Value tensors are cached in memory. During decode, each newly generated token computes only its own Query, Key, and Value, appends the new K/V pair to the cache, and attends over prior steps without recomputing the prompt.",
]


def _payload(question, paragraphs, active="p-0", previous=None, local_only=True, explicit=None):
    return {
        "request_id": 7,
        "question": question,
        "article_title": "Test Essay",
        "active_paragraph_id": active,
        "paragraphs": [{"id": f"p-{i}", "text": t} for i, t in enumerate(paragraphs)],
        "previous": previous,
        "local_only": local_only,
        "explicit_paragraph_id": explicit,
    }


class TestAskResolver(unittest.TestCase):
    def assertSingleShow(self, res, otype=None):
        self.assertEqual(res["action"], "show", res)
        obj = res["object"]
        self.assertIn(obj["type"], ("diagram", "quick", "ink"))
        if otype:
            self.assertEqual(obj["type"], otype)
        return obj

    def test_heat_pump_winter_question_returns_cycle_diagram(self):
        res = ask.resolve_ask(_payload("How can this thing pull heat out of freezing air?", ESSAY_1, active="p-1"))
        obj = self.assertSingleShow(res, "diagram")
        self.assertEqual(obj["kind"], "CYCLE")
        self.assertEqual(obj["theme"], "thermal")
        self.assertEqual(obj["anchor"]["paragraph_id"], "p-1")
        self.assertEqual(obj["anchor"]["quote"], "absorbing ambient heat even in winter")
        self.assertIn('data-kind="CYCLE"', obj["svg_inline"])
        self.assertEqual(svg_lint.lint_svg(obj["svg_inline"]), [])
        self.assertEqual(obj["hero_step"], 0)
        self.assertIn("refrigerant", obj["answer"].lower())

    def test_compressor_follow_up_returns_quick(self):
        prev = {"term": "Heat pump", "paragraph_id": "p-1", "answer": "x", "quote": "absorbing ambient heat even in winter"}
        res = ask.resolve_ask(_payload("what does the compressor actually do?", ESSAY_1, active="p-1", previous=prev))
        obj = self.assertSingleShow(res, "quick")
        self.assertEqual(obj["anchor"]["paragraph_id"], "p-1")
        self.assertIn("compressor", obj["answer"].lower())
        self.assertIn(obj["anchor"]["quote"], ESSAY_1[1])

    def test_flip_to_cooling_is_control_not_question(self):
        res = ask.resolve_ask(_payload("Flip to cooling.", ESSAY_1, active="p-1"))
        self.assertEqual(res["action"], "control")
        self.assertEqual(res["command"], "cooling")

    def test_why_cooling_is_a_question(self):
        res = ask.resolve_ask(_payload("Why does cooling mode reverse the loop?", ESSAY_1, active="p-1"))
        obj = self.assertSingleShow(res)
        self.assertIn("cooling", (obj["answer"] + obj.get("subtitle", "")).lower())

    def test_where_does_it_say_returns_ink_on_previous_quote(self):
        prev = {"term": "Heat pump", "paragraph_id": "p-1", "answer": "x", "quote": "absorbing ambient heat even in winter"}
        res = ask.resolve_ask(_payload("Where does it say that?", ESSAY_1, active="p-1", previous=prev))
        obj = self.assertSingleShow(res, "ink")
        self.assertEqual(obj["anchor"]["quote"], "absorbing ambient heat even in winter")
        self.assertEqual(obj["anchor"]["paragraph_id"], "p-1")

    def test_induction_question_routes_to_circuit_rig(self):
        res = ask.resolve_ask(_payload("And why does an induction stove heat the pan instead of the glass?", ESSAY_1, active="p-1"))
        obj = self.assertSingleShow(res, "diagram")
        self.assertEqual(obj["anchor"]["paragraph_id"], "p-2")
        self.assertEqual(obj["kind"], "CIRCUIT")
        self.assertEqual(svg_lint.lint_svg(obj["svg_inline"]), [])

    def test_garbage_disposal_and_noise_cancellation(self):
        r1 = ask.resolve_ask(_payload("No sharp blades? How does a garbage disposal grind scraps?", ESSAY_1, active="p-0"))
        o1 = self.assertSingleShow(r1, "diagram")
        self.assertEqual(o1["anchor"]["paragraph_id"], "p-3")
        self.assertEqual(o1["kind"], "MECHANISM")
        r2 = ask.resolve_ask(_payload("How do noise-cancelling headphones cancel sound?", ESSAY_1, active="p-0"))
        o2 = self.assertSingleShow(r2, "diagram")
        self.assertEqual(o2["anchor"]["paragraph_id"], "p-4")
        self.assertEqual(o2["theme"], "wave")
        self.assertEqual(svg_lint.lint_svg(o1["svg_inline"]), [])
        self.assertEqual(svg_lint.lint_svg(o2["svg_inline"]), [])

    def test_hibernation_returns_states_diagram(self):
        res = ask.resolve_ask(_payload("How does hibernation save so much energy?", ESSAY_2, active="p-0"))
        obj = self.assertSingleShow(res, "diagram")
        self.assertEqual(obj["kind"], "STATES")
        self.assertEqual(obj["anchor"]["paragraph_id"], "p-1")
        self.assertEqual(svg_lint.lint_svg(obj["svg_inline"]), [])

    def test_transformer_topics(self):
        r1 = ask.resolve_ask(_payload("How does masked self-attention work?", ESSAY_3, active="p-0"))
        o1 = self.assertSingleShow(r1, "diagram")
        self.assertEqual(o1["anchor"]["paragraph_id"], "p-1")
        self.assertEqual(o1["kind"], "FLOW")
        r2 = ask.resolve_ask(_payload("What is the KV cache?", ESSAY_3, active="p-0"))
        o2 = self.assertSingleShow(r2, "diagram")
        self.assertEqual(o2["anchor"]["paragraph_id"], "p-3")
        self.assertEqual(o2["kind"], "STACK")
        r3 = ask.resolve_ask(_payload("What is Simpson's paradox?", ESSAY_3, active="p-0"))
        o3 = self.assertSingleShow(r3, "quick")
        self.assertEqual(o3["anchor"]["paragraph_id"], "p-2")
        self.assertEqual(svg_lint.lint_svg(o1["svg_inline"]), [])
        self.assertEqual(svg_lint.lint_svg(o2["svg_inline"]), [])

    def test_control_commands(self):
        self.assertEqual(ask.resolve_ask(_payload("next step", ESSAY_1))["command"], "next")
        r = ask.resolve_ask(_payload("step 3", ESSAY_1))
        self.assertEqual((r["action"], r["command"], r["value"]), ("control", "step", 3))
        self.assertEqual(ask.resolve_ask(_payload("run motor", ESSAY_1))["command"], "play")
        self.assertEqual(ask.resolve_ask(_payload("pause", ESSAY_1))["command"], "pause")
        self.assertEqual(ask.resolve_ask(_payload("go back", ESSAY_1))["command"], "back")
        self.assertEqual(ask.resolve_ask(_payload("replay", ESSAY_1))["command"], "replay")

    def test_off_topic_returns_no_match_and_keeps_suggestions(self):
        res = ask.resolve_ask(_payload("What is the capital of France?", ESSAY_1, active="p-1"))
        self.assertEqual(res["action"], "no_match")
        self.assertNotIn("object", res)
        self.assertIn("couldn't find", res["message"].lower())
        self.assertIsInstance(res.get("suggestions"), list)

    def test_empty_question_is_no_match(self):
        res = ask.resolve_ask(_payload("   ", ESSAY_1))
        self.assertEqual(res["action"], "no_match")
        self.assertIn("ask a question", res["message"].lower())

    def test_explicit_paragraph_overrides_ranking(self):
        res = ask.resolve_ask(_payload("How does this work?", ESSAY_1, active="p-0", explicit="p-3"))
        obj = self.assertSingleShow(res)
        self.assertEqual(obj["anchor"]["paragraph_id"], "p-3")

    def test_invented_quote_is_replaced_with_real_passage_text(self):
        fake_topic = {
            "id": "x", "term": "X", "aliases": ["xylophone"], "paragraph_keywords": [],
            "default_intent": "q",
            "intents": [{"id": "q", "match": ["xylophone"], "type": "quick", "anchor_quote": "this quote does not exist", "answer": "a"}],
        }
        orig = ask._EXAMPLES
        try:
            ask._EXAMPLES = {"version": 1, "ink_keywords": [], "topics": [fake_topic]}
            res = ask.resolve_ask(_payload("Tell me about the xylophone", ESSAY_1, active="p-1"))
            obj = res["object"]
            self.assertEqual(res["action"], "show")
            self.assertIn(obj["anchor"]["quote"], ESSAY_1[1])
        finally:
            ask._EXAMPLES = orig

    def test_malformed_payloads_never_raise(self):
        for payload in (None, {}, {"question": 123}, {"question": "hi", "paragraphs": "bad"}, {"question": "hi", "paragraphs": [{"id": 1}]}):
            res = ask.resolve_ask(payload)
            self.assertIn(res["action"], ("show", "control", "no_match"))

    def test_one_object_contract(self):
        qs = [
            "How can a heat pump pull heat from freezing air?",
            "What does the reversing valve do?",
            "What are eddy currents?",
            "Where does it say that?",
            "What does the compressor do?",
        ]
        for q in qs:
            res = ask.resolve_ask(_payload(q, ESSAY_1, active="p-1"))
            self.assertEqual(res["action"], "show")
            self.assertEqual(list(res.keys()).count("object"), 1)
            self.assertNotIn("objects", res)


if __name__ == "__main__":
    unittest.main()
