"""Regression tests for structured table preservation in article payloads."""

import unittest
from unittest.mock import patch

import ask
import decision
import server


TABLE = {
    "title": "Quarterly results",
    "header": ["Metric", "2023", "2024"],
    "rows": [
        ["Revenue", "120", "150"],
        ["Cost", "80", "92"],
    ],
}
MARKDOWN_TABLE = (
    "Quarterly results\n\n"
    "| Metric | 2023 | 2024 |\n"
    "| --- | --- | --- |\n"
    "| Revenue | 120 | 150 |\n"
    "| Cost | 80 | 92 |"
)


class FakeNexus:
    model = "fake-model"

    def chat(self, _payload, timeout=0):
        return {
            "model": self.model,
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "choices": [{
                "message": {
                    "content": '{"decisions":[{"paragraph_id":"t-0","term":"Revenue comparison",'
                               '"anchor_phrase":"Revenue","reason":"compares matching rows",'
                               '"excerpt":"","action":"VISUALIZE"}]}'
                }
            }],
        }

    def plan_topic(self, _term, _excerpt, enforce_kind=None):
        return {
            "kind": "FLOW",
            "theme": "general",
            "subtitle": "comparison",
            "items": [{"label": "Revenue", "body": " rises", "icon": "spark", "stat": "120"}],
            "meta": {},
            "model": self.model,
        }

    def close(self):
        pass


class TablePreservationTest(unittest.TestCase):
    def test_server_accepts_rectangular_table_and_rejects_ragged_table(self):
        paragraph = {"id": "t-0", "text": MARKDOWN_TABLE, "top": 0, "height": 100, "table": TABLE}
        self.assertTrue(server._valid_paragraph(paragraph))
        ragged = dict(paragraph)
        ragged["table"] = {**TABLE, "rows": [["Revenue", "120"]]}
        self.assertFalse(server._valid_paragraph(ragged))

    def test_score_paragraphs_keeps_structured_table_with_block(self):
        scored = decision.score_paragraphs([
            {"id": "t-0", "text": MARKDOWN_TABLE, "top": 0, "height": 100, "table": TABLE},
        ])
        self.assertEqual(scored[0]["table"], TABLE)

    def test_analyze_article_carries_table_into_slots_and_diagrams(self):
        paragraph = {
            "id": "t-0",
            "text": MARKDOWN_TABLE,
            "top": 0,
            "height": 140,
            "in_viewport": True,
            "table": TABLE,
        }
        with patch.object(decision, "_render_svg_pair", return_value=("<svg/>", "<svg/>", 1.0)):
            result = decision.analyze_article([paragraph], margin_px=360, max_slots=1, nexus=FakeNexus())
        self.assertEqual(result["slots"][0]["table"], TABLE)
        self.assertEqual(result["diagrams"][0]["table"], TABLE)
        self.assertIn("| Revenue | 120 | 150 |", result["slots"][0]["excerpt"])

    def test_ask_live_path_receives_and_returns_source_table(self):
        seen = {}
        original_live = ask._live_object
        original_cache = dict(ask._CACHE)
        ask._CACHE.clear()

        def fake_live(question, paragraph_text, paragraph_id, api_key, table=None):
            seen["table"] = table
            seen["text"] = paragraph_text
            return {
                "type": "quick",
                "term": "Revenue comparison",
                "anchor": {"paragraph_id": paragraph_id, "quote": ""},
                "answer": "a",
                "grounded": False,
                **({"source_table": table} if table else {}),
            }

        ask._live_object = fake_live
        try:
            result = ask.resolve_ask({
                "request_id": 1,
                "question": "what changed for zorblax revenue",
                "paragraphs": [{"id": "t-0", "text": MARKDOWN_TABLE, "table": TABLE}],
                "active_paragraph_id": "t-0",
                "local_only": False,
            }, api_key="fake")
        finally:
            ask._live_object = original_live
            ask._CACHE.clear()
            ask._CACHE.update(original_cache)
        self.assertEqual(result["source"], "live")
        self.assertEqual(seen["table"], TABLE)
        self.assertEqual(result["object"]["source_table"], TABLE)
        self.assertIn("| Cost | 80 | 92 |", seen["text"])


if __name__ == "__main__":
    unittest.main()
