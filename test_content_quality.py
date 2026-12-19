"""Tests for rich_nexus content-quality guard (is_meta_text / validate_rich_plan)."""
import unittest

import rich_nexus as rn


def _plan(**over):
    plan = {
        "kind": "FLOW",
        "theme": "general",
        "subtitle": "Three steps",
        "items": [
            {"label": "A", "body": "a", "icon": "spark", "stat": "1"},
            {"label": "B", "body": "b", "icon": "spark", "stat": "2"},
            {"label": "C", "body": "c", "icon": "spark", "stat": "3"},
        ],
        "modes": [],
        "gauges": [],
    }
    plan.update(over)
    return plan


class TestIsMetaText(unittest.TestCase):
    def test_meta_positives(self):
        positives = [
            "excerpt",
            "Transformer paper excerpt (cropped)",
            "cropped text",
            "text fragment",
            "screenshot region",
            "OCR",
            "partial words",
            "cut off at both edges",
            "dark-background prose is cut off at both edges",
            "readability",
            "overlay",
            "annotation",
            "Prose, not equation",
            "Encoder mention",
            "visible content",
            "side by side",
            "layered diagram",
            "correct model",
            "Correct mental model",
            "Common pitfall",
            "Tradeoff to keep in view",
            "Evidence in the excerpt",
            "Pitfalls & Tradeoffs",
            "source image",
            "text region",
            "low contrast",
            "OCR text from the screenshot",
        ]
        for text in positives:
            with self.subTest(text=text):
                self.assertTrue(rn.is_meta_text(text), text)

    def test_real_concepts_are_not_meta(self):
        negatives = [
            "Scaled Dot-Product Attention",
            "Encoder stack",
            "Self-attention",
            "Heat pump",
            "Eddy currents in pan",
            "Softmax weights",
            "Decoder block",
            "KV cache",
            "Deadweight loss triangle",
            "Transformer architecture",
            "Multi-head attention",
            "Bias-variance tradeoff",
            "Partial derivative",
            "Cutoff frequency",
            "Image segmentation",
            "Overlay network",
            "Fragment shader",
            "Crop rotation",
            "Region growing",
            "First step",
            "A",
            "",
        ]
        for text in negatives:
            with self.subTest(text=text):
                self.assertFalse(rn.is_meta_text(text), text)

    def test_word_boundaries_and_non_strings(self):
        self.assertFalse(rn.is_meta_text("Errors that occur during training"))
        self.assertFalse(rn.is_meta_text("Self-attention"))
        self.assertTrue(rn.is_meta_text("OCR"))
        self.assertFalse(rn.is_meta_text(None))
        self.assertFalse(rn.is_meta_text(123))

    def test_clean_concept_term(self):
        self.assertEqual(rn.clean_concept_term("Transformer architecture (cropped)"),
                         "Transformer architecture")
        self.assertEqual(rn.clean_concept_term("Transformer paper excerpt (cropped)"), "")
        self.assertEqual(rn.clean_concept_term("Cropped text fragment", fallback="Transformer"),
                         "Transformer")
        self.assertEqual(rn.clean_concept_term("  KV cache  "), "KV cache")


class TestValidateRichPlanMetaGuard(unittest.TestCase):
    def test_valid_generic_plan_passes(self):
        out = rn.validate_rich_plan(_plan())
        self.assertEqual([it["label"] for it in out["items"]], ["A", "B", "C"])

    def test_valid_concept_plan_passes(self):
        out = rn.validate_rich_plan(_plan(
            kind="PARTS",
            theme="compute",
            subtitle="Queries and keys score each token",
            items=[
                {"label": "Query and key dot product", "body": "Each query is dotted with every key to produce a score.",
                 "icon": "sigma", "stat": "QKᵀ"},
                {"label": "Softmax weights", "body": "Scores are scaled and passed through softmax so they sum to one.",
                 "icon": "curve", "stat": "sum = 1"},
                {"label": "Weighted value sum", "body": "Weights blend value vectors into the context for each token.",
                 "icon": "stack", "stat": "softmax(QKᵀ)V"},
            ],
        ))
        self.assertEqual(out["items"][0]["label"], "Query and key dot product")

    def test_meta_term_rejected(self):
        with self.assertRaises(ValueError) as ctx:
            rn.validate_rich_plan(_plan(term="Transformer paper excerpt (cropped)"))
        self.assertIn("meta/artifact content in plan", str(ctx.exception))

    def test_strong_meta_label_rejected(self):
        for label in ("Prose, not equation", "Encoder mention", "Correct mental model",
                      "Common pitfall", "Evidence in the excerpt", "Tradeoff to keep in view",
                      "Cropped text"):
            with self.subTest(label=label):
                plan = _plan()
                plan["items"][1]["label"] = label
                with self.assertRaises(ValueError) as ctx:
                    rn.validate_rich_plan(plan)
                self.assertIn("meta/artifact content in plan", str(ctx.exception))

    def test_two_weak_meta_labels_rejected(self):
        plan = _plan()
        plan["items"][0]["label"] = "Source image"
        plan["items"][1]["label"] = "Visible in capture"
        with self.assertRaises(ValueError) as ctx:
            rn.validate_rich_plan(plan)
        self.assertIn("meta/artifact content in plan", str(ctx.exception))

    def test_single_weak_meta_label_tolerated(self):
        plan = _plan()
        plan["items"][0]["label"] = "Source image"
        out = rn.validate_rich_plan(plan)
        self.assertEqual(out["items"][0]["label"], "Source image")

    def test_structural_errors_still_raise(self):
        with self.assertRaises(ValueError):
            rn.validate_rich_plan(_plan(kind="NOPE"))
        with self.assertRaises(ValueError):
            rn.validate_rich_plan(_plan(items=[]))
        with self.assertRaises(ValueError):
            rn.validate_rich_plan(_plan(subtitle="   "))

    def test_prompt_contains_content_quality_rules(self):
        prompt = rn.SYSTEM_PROMPT
        self.assertIn("Name the concept, never the capture", prompt)
        self.assertIn("Pitfalls & Tradeoffs", prompt)
        self.assertIn("noisy or fragmentary", prompt)
        self.assertIn("CURVE", prompt)


if __name__ == "__main__":
    unittest.main()
