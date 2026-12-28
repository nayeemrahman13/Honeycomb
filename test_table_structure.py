import base64
import io
import json
import unittest
from unittest.mock import patch

import lesson_contract
import lesson_planner
import server
from table_structure.inference import (
    _header_row_count,
    _split_text_across_columns,
    build_table_from_grid,
    extract_table_from_crop,
)


TEXTS = [
    ["Metric", "2023", "2024"],
    ["Revenue", "120", "150"],
    ["Cost", "80", "92"],
    ["Margin", "40", "58"],
]
EXPECTED_TABLE = {
    "title": "",
    "header": ["Metric", "2023", "2024"],
    "rows": [
        ["Revenue", "120", "150"],
        ["Cost", "80", "92"],
        ["Margin", "40", "58"],
    ],
}


def line_level_blocks(width=640, height=260, crop=None):
    crop = crop or {"x": 0.0, "y": 0.0, "w": 1.0, "h": 1.0}
    xs = [20, 220, 420, 620]
    ys = [20, 70, 120, 170, 220]
    blocks = []
    for ri, row in enumerate(TEXTS):
        text = " ".join(row)
        x0 = xs[0] + 18
        y0 = ys[ri] + 12
        x1 = xs[-2] + 18 + len(row[-1]) * 7
        lx = x0 / width
        ly = y0 / height
        lw = (x1 - x0) / width
        lh = 16 / height
        blocks.append({
            "id": "o%d" % ri,
            "text": text,
            "x": crop["x"] + lx * crop["w"],
            "y": crop["y"] + ly * crop["h"],
            "w": lw * crop["w"],
            "h": lh * crop["h"],
        })
    return blocks


def table_image_data_url():
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        raise unittest.SkipTest("Pillow is optional for table-structure tests")
    img = Image.new("RGB", (640, 260), "white")
    draw = ImageDraw.Draw(img)
    xs = [20, 220, 420, 620]
    ys = [20, 70, 120, 170, 220]
    for x in xs:
        draw.line([(x, ys[0]), (x, ys[-1])], fill="black", width=2)
    for y in ys:
        draw.line([(xs[0], y), (xs[-1], y)], fill="black", width=2)
    for ri, row in enumerate(TEXTS):
        for ci, text in enumerate(row):
            draw.text((xs[ci] + 18, ys[ri] + 12), text, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


class TableStructureTests(unittest.TestCase):
    def test_line_level_ocr_tokens_stay_whole_across_columns(self):
        columns = [
            {"box": [20, 0, 220, 30]},
            {"box": [220, 0, 420, 30]},
            {"box": [420, 0, 620, 30]},
        ]
        parts = _split_text_across_columns(
            "Revenue 120 150",
            [38, 0, 560, 20],
            columns,
            [0, 1, 2],
        )
        self.assertEqual(parts, {0: "Revenue", 1: "120", 2: "150"})

    def test_grid_builder_preserves_shape(self):
        grid = [
            {0: "Metric", 1: "2023", 2: "2024"},
            {0: "Revenue", 1: "120", 2: "150"},
            {0: "Cost", 1: "80", 2: "92"},
        ]
        self.assertEqual(
            build_table_from_grid(grid, header_count=1),
            {
                "title": "",
                "header": ["Metric", "2023", "2024"],
                "rows": [["Revenue", "120", "150"], ["Cost", "80", "92"]],
            },
        )

    def test_crop_router_gates_non_table_before_structure_model(self):
        data_url = "data:image/png;base64," + base64.b64encode(b"crop").decode()
        payload = {"crop": data_url.split(",", 1)[1], "mime": "image/png"}
        crop_rect = {"x": 0, "y": 0, "w": 1, "h": 1}
        with patch("crop_classifier.inference.classify_data_url", return_value={"label": "text"}), \
             patch("table_structure.inference.extract_table_from_crop") as extract:
            scan = server._reconstruct_circled_table(payload, payload["crop"], [], crop_rect)
            self.assertIsNone(scan["reconstruction"])
        extract.assert_not_called()

    def test_planner_exposes_table_as_structure_and_visible_element(self):
        ctx = {
            "kind": "circle",
            "question": "",
            "blocks": line_level_blocks(),
            "selection": {
                "ocr_blocks": line_level_blocks(),
                "verified": True,
                "table": EXPECTED_TABLE,
            },
            "flags": {},
            "session_id": "s",
            "followup": False,
        }
        payload = lesson_planner.lesson_context_for_model(ctx)
        self.assertEqual(payload["table"]["header"], EXPECTED_TABLE["header"])
        self.assertEqual(payload["table"]["rows"], EXPECTED_TABLE["rows"])
        quick_payload = lesson_planner.quick_context_for_model(ctx)
        self.assertEqual(quick_payload["table"]["rows"], EXPECTED_TABLE["rows"])
        brief_payload = lesson_planner.quick_brief_context_for_model(ctx)
        self.assertEqual(brief_payload["table"]["rows"], EXPECTED_TABLE["rows"])
        element = lesson_planner.source_table_element(ctx)
        self.assertEqual(element["t"], "table")
        self.assertEqual(element["header"], EXPECTED_TABLE["header"])
        self.assertEqual(element["rows"], EXPECTED_TABLE["rows"])

    def test_source_table_insertion_preserves_leading_notes(self):
        ctx = {
            "kind": "circle",
            "selection": {"verified": True, "table": EXPECTED_TABLE},
        }
        lesson = {
            "beats": [{
                "id": "b1",
                "elements": [
                    {"t": "note", "id": "warning", "text": "Units do not compare."},
                    {"t": "text", "id": "copy", "text": "Fallback copy."},
                ],
            }],
        }
        out = lesson_planner.lesson_with_source_table(lesson, ctx)
        kinds = [element["t"] for element in out["beats"][0]["elements"]]
        self.assertEqual(kinds, ["note", "table", "text"])

    def test_headerless_grid_preserves_first_data_row(self):
        grid = [
            ["Revenue", "120", "150"],
            ["Cost", "80", "92"],
        ]
        self.assertEqual(
            build_table_from_grid(grid, header_count=0),
            {
                "title": "",
                "header": ["Column 1", "Column 2", "Column 3"],
                "rows": [["Revenue", "120", "150"], ["Cost", "80", "92"]],
            },
        )
        rows = [{"box": [0, 20, 100, 40]}]
        overlapping = [{"box": [0, 20, 100, 50]}]
        separate = [{"box": [0, 50, 100, 70]}]
        self.assertEqual(_header_row_count(overlapping, rows), 1)
        self.assertEqual(_header_row_count(separate, rows), 0)
        self.assertEqual(_header_row_count([], rows), 0)

    def test_blank_middle_column_keeps_its_position(self):
        grid = [
            ["Revenue", "", "150"],
            ["Cost", "", "92"],
        ]
        table = build_table_from_grid(grid, header_count=0)
        self.assertEqual(table["header"], ["Column 1", "Column 2", "Column 3"])
        self.assertEqual(table["rows"], [["Revenue", "", "150"], ["Cost", "", "92"]])

    def test_headerless_single_data_row_is_not_discarded(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow is optional for table-structure tests")
        img = Image.new("RGB", (100, 40), "white")
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
        detections = [
            {"label": "table row", "score": 0.9, "box": [0, 0, 100, 40]},
            {"label": "table column", "score": 0.9, "box": [0, 0, 50, 40]},
            {"label": "table column", "score": 0.9, "box": [50, 0, 100, 40]},
        ]
        blocks = [
            {"id": "a", "text": "Revenue", "x": 0.05, "y": 0.25, "w": 0.35, "h": 0.5},
            {"id": "b", "text": "120", "x": 0.55, "y": 0.25, "w": 0.25, "h": 0.5},
        ]
        with patch("table_structure.inference.detect_structure", return_value=(detections, 1.0)):
            result = extract_table_from_crop(data_url, blocks, {"x": 0, "y": 0, "w": 1, "h": 1})
        self.assertIsNotNone(result)
        self.assertEqual(result["table"]["header"], ["Column 1", "Column 2"])
        self.assertEqual(result["table"]["rows"], [["Revenue", "120"]])
        self.assertEqual(result["meta"]["header_rows"], 0)

    def test_source_table_insertion_avoids_later_beat_id_collision(self):
        ctx = {
            "kind": "circle",
            "selection": {"verified": True, "table": EXPECTED_TABLE},
        }
        lesson = {
            "subject": "Quarterly results",
            "depth": "simple",
            "anchor": "",
            "beats": [
                {
                    "id": "b1",
                    "caption": "Start with the table.",
                    "basis": "source",
                    "sources": [],
                    "elements": [{"t": "text", "id": "w1", "text": "Opening."}],
                },
                {
                    "id": "b2",
                    "caption": "Compare the rows.",
                    "basis": "source",
                    "sources": [],
                    "elements": [{
                        "t": "table",
                        "id": "sourceTable",
                        "header": EXPECTED_TABLE["header"],
                        "rows": EXPECTED_TABLE["rows"],
                    }],
                },
            ],
        }
        out = lesson_planner.lesson_with_source_table(lesson, ctx)
        ids = [
            element.get("id")
            for beat in out["beats"]
            for element in beat["elements"]
        ]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(out["beats"][0]["elements"][0]["id"], "circledTable")
        checked = lesson_contract.validate_lesson(out, source_ids=[], verified_crop=True)
        self.assertTrue(checked["ok"], checked.get("errors"))

    def test_followup_prior_exposes_saved_table(self):
        ctx = {
            "kind": "followup",
            "question": "which row grew?",
            "blocks": [],
            "selection": None,
            "prior": {"subject": "Results", "beats": [], "table": EXPECTED_TABLE},
            "flags": {},
            "session_id": "s",
            "followup": True,
        }
        payload = lesson_planner.lesson_context_for_model(ctx)
        self.assertEqual(payload["table"], EXPECTED_TABLE)
        self.assertTrue(payload["flags"]["has_structured_table"])

    def test_store_lesson_prior_saves_bounded_table(self):
        key = "test-table-prior"
        ctx = {
            "kind": "circle",
            "blocks": [],
            "selection": {"verified": True, "table": EXPECTED_TABLE},
        }
        lesson = {
            "subject": "Results",
            "beats": [{"id": "b1", "caption": "Read the table.", "basis": "source", "sources": []}],
        }
        try:
            server._store_lesson_prior(ctx, lesson, {"params": {}}, key)
            prior, status = server._CANVAS_SESSIONS.get_prior(key)
            self.assertEqual(status, "ok")
            self.assertEqual(prior["table"], EXPECTED_TABLE)
        finally:
            server._CANVAS_SESSIONS.revoke(key)

    def test_lesson_contract_accepts_rectangular_table(self):
        lesson = {
            "subject": "Quarterly results",
            "depth": "simple",
            "anchor": "",
            "beats": [{
                "id": "b1",
                "caption": "Read the circled table.",
                "basis": "source",
                "sources": [],
                "elements": [{
                    "t": "table",
                    "id": "sourceTable",
                    "title": "Circled table",
                    "header": EXPECTED_TABLE["header"],
                    "rows": EXPECTED_TABLE["rows"],
                }],
            }],
        }
        update = {
            "v": 2,
            "request_id": "r1",
            "lesson_id": "l1",
            "rev": 1,
            "phase": "complete",
            "final": True,
            "lesson": lesson,
        }
        checked = lesson_contract.validate_lesson_update(update, source_ids=[], verified_crop=True)
        self.assertTrue(checked["ok"], checked.get("errors"))

    def test_circled_table_end_to_end_extraction_with_optional_models(self):
        try:
            import crop_classifier.inference  # noqa: F401
            import onnxruntime  # noqa: F401
        except ImportError:
            self.skipTest("optional ONNX runtime is not installed")
        data_url = table_image_data_url()
        encoded = data_url.split(",", 1)[1]
        crop = {"x": 0.2, "y": 0.3, "w": 0.4, "h": 0.3}
        blocks = line_level_blocks(crop=crop)
        scan = server._reconstruct_circled_table(
            {"mime": "image/png"},
            encoded,
            blocks,
            crop,
        )
        if not scan or scan.get("reconstruction") is None:
            self.skipTest("local classifier or detector artifact is unavailable")
        result = scan["reconstruction"]
        self.assertEqual(result["table"], EXPECTED_TABLE)
        self.assertEqual(result["meta"]["rows"], 3)
        self.assertEqual(result["meta"]["columns"], 3)
        self.assertGreaterEqual(result["meta"]["inference_ms"], 0)


if __name__ == "__main__":
    unittest.main()
