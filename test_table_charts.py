"""Regression tests for truthful charts generated from structured tables."""

import unittest

import ask
import decision
import render
import table_chart


ROW_MAJOR_TABLE = {
    "title": "Quarterly results",
    "header": ["Quarter", "Revenue", "Cost"],
    "rows": [
        ["Q1", "120", "80"],
        ["Q2", "135", "86"],
        ["Q3", "150", "92"],
        ["Q4", "168", "97"],
    ],
}
COLUMN_MAJOR_TABLE = {
    "title": "Annual results",
    "header": ["Metric", "2023", "2024"],
    "rows": [
        ["Revenue", "120", "150"],
        ["Cost", "80", "92"],
    ],
}
UNPLOTTABLE_TABLE = {
    "title": "Feature matrix",
    "header": ["Feature", "Basic", "Pro"],
    "rows": [
        ["Search", "yes", "yes"],
        ["Export", "no", "yes"],
    ],
}
ITEMS = [
    {"label": "Revenue", "body": "Revenue rises.", "icon": "spark", "stat": "120→168"},
    {"label": "Cost", "body": "Cost rises more slowly.", "icon": "spark", "stat": "80→97"},
    {"label": "Profit", "body": "Profit widens.", "icon": "spark", "stat": "40→71"},
]


class FlowTableNexus:
    model = "fake-model"

    def chat(self, _payload, timeout=0):
        return {
            "model": self.model,
            "usage": {"prompt_tokens": 1, "completion_tokens": 1},
            "choices": [{
                "message": {
                    "content": '{"decisions":[{"paragraph_id":"t-0","term":"Quarterly revenue",'
                               '"anchor_phrase":"Revenue","reason":"numeric rows",'
                               '"excerpt":"","action":"VISUALIZE"}]}'
                }
            }],
        }

    def plan_topic(self, _term, _excerpt, enforce_kind=None):
        return {
            "kind": "FLOW",
            "theme": "general",
            "subtitle": "table comparison",
            "items": ITEMS,
            "meta": {},
            "model": self.model,
        }

    def close(self):
        pass


class TableChartTest(unittest.TestCase):
    def test_row_and_column_major_tables_are_chartable_in_correct_orientation(self):
        row = table_chart.chart_data(ROW_MAJOR_TABLE)
        self.assertEqual(row["orientation"], "row-major")
        self.assertEqual(row["x_raw"], ["Q1", "Q2", "Q3", "Q4"])
        self.assertEqual([s["name"] for s in row["series"]], ["Revenue", "Cost"])
        self.assertEqual(row["series"][0]["values"], [120.0, 135.0, 150.0, 168.0])

        col = table_chart.chart_data(COLUMN_MAJOR_TABLE)
        self.assertEqual(col["orientation"], "column-major")
        self.assertEqual(col["x_raw"], ["2023", "2024"])
        self.assertEqual([s["name"] for s in col["series"]], ["Revenue", "Cost"])
        self.assertEqual(col["series"][0]["values"], [120.0, 150.0])

    def test_decimal_commas_and_month_headers_keep_correct_orientation_and_scale(self):
        prices = {
            "title": "Prices",
            "header": ["Metric", "Jan", "Feb"],
            "rows": [
                ["Revenue", "€1,95", "€2,05"],
                ["Cost", "€1,20", "€1,30"],
            ],
        }
        data = table_chart.chart_data(prices)
        self.assertIsNotNone(data)
        self.assertEqual(data["orientation"], "column-major")
        self.assertEqual(data["x_raw"], ["Jan", "Feb"])
        self.assertEqual([s["name"] for s in data["series"]], ["Revenue", "Cost"])
        self.assertEqual(data["series"][0]["values"], [1.95, 2.05])
        self.assertEqual(table_chart.parse_number("1,234"), 1234.0)
        self.assertEqual(table_chart.parse_number("12,34,567"), 1234567.0)

        gaps = {
            "title": "Monthly revenue",
            "header": ["Metric", "Jan", "Feb", "Jun"],
            "rows": [["Revenue", "10", "20", "50"]],
        }
        data = table_chart.chart_data(gaps)
        self.assertEqual(data["x_values"], [1, 2, 6])

        row_major_gaps = {
            "title": "Monthly revenue",
            "header": ["Month", "Revenue"],
            "rows": [["Jan", "10"], ["Feb", "20"], ["Jun", "50"]],
        }
        data = table_chart.chart_data(row_major_gaps)
        self.assertEqual(data["x_values"], [1, 2, 6])

    def test_time_coordinates_infer_rollovers_partial_years_and_short_years(self):
        self.assertEqual(table_chart._time_coordinates(["Nov", "Dec", "Jan"]), [11, 12, 13])
        self.assertEqual(table_chart._time_coordinates(["Q3", "Q4", "Q1"]), [3, 4, 5])
        self.assertEqual(
            table_chart._time_coordinates(["Jan 2025", "Feb", "Mar"]),
            [2025 * 12 + 1, 2025 * 12 + 2, 2025 * 12 + 3],
        )
        self.assertEqual(
            table_chart._time_coordinates(["Jan", "Feb", "Mar 2025"]),
            [2025 * 12 + 1, 2025 * 12 + 2, 2025 * 12 + 3],
        )
        self.assertEqual(
            table_chart._time_coordinates(["Dec 99", "Jan 2000"]),
            [1999 * 12 + 12, 2000 * 12 + 1],
        )
        self.assertEqual(
            table_chart._time_coordinates(["Mar 2025", "Feb", "Jan 2025"]),
            [2025 * 12 + 3, 2025 * 12 + 2, 2025 * 12 + 1],
        )
        self.assertEqual(
            table_chart._time_coordinates(["Jan 2025", "Oct", "Nov", "Dec", "Jan 2026"]),
            [
                2025 * 12 + 1,
                2025 * 12 + 10,
                2025 * 12 + 11,
                2025 * 12 + 12,
                2026 * 12 + 1,
            ],
        )
        self.assertEqual(table_chart._time_coordinates(["APRİL", "May"]), [4, 5])

        partial_years = {
            "title": "Monthly revenue",
            "header": ["Metric", "Jan 2025", "Feb", "Mar"],
            "rows": [["Revenue", "10", "20", "30"]],
        }
        data = table_chart.chart_data(partial_years)
        self.assertEqual(data["orientation"], "column-major")
        self.assertEqual(data["x_values"], [2025 * 12 + 1, 2025 * 12 + 2, 2025 * 12 + 3])

        unsorted_dates = {
            "title": "Monthly revenue",
            "header": ["Metric", "Mar 2025", "Jan 2025", "Feb 2025"],
            "rows": [["Revenue", "30", "10", "20"]],
        }
        data = table_chart.chart_data(unsorted_dates)
        self.assertEqual(data["x_raw"], ["Jan 2025", "Feb 2025", "Mar 2025"])
        self.assertEqual(data["series"][0]["values"], [10.0, 20.0, 30.0])

        repeated_dates = {
            "title": "Monthly revenue",
            "header": ["Month", "Revenue"],
            "rows": [["Feb 2025", "20"], ["Jan 2025", "10"], ["Jan 2025", "11"]],
        }
        data = table_chart.chart_data(repeated_dates)
        self.assertEqual(data["x_raw"], ["Jan 2025", "Jan 2025", "Feb 2025"])
        self.assertEqual(data["x_values"], [2025 * 12 + 1, 2025 * 12 + 1, 2025 * 12 + 2])
        self.assertEqual(data["series"][0]["values"], [10.0, 11.0, 20.0])

    def test_small_distinct_axis_limits_do_not_both_label_zero(self):
        table = {
            "title": "Small values",
            "header": ["Sample", "Rate"],
            "rows": [["A", "0.001"], ["B", "0.002"]],
        }
        svg = render.svg_for_uncached(
            "CURVE",
            "Small values",
            ITEMS,
            meta={"table": table, "theme": "general"},
        ).decode()
        self.assertIn("0.001", svg)
        self.assertIn("0.002", svg)

    def test_chartable_table_planning_enforces_curve_before_validation(self):
        class ChartNexus:
            def __init__(self):
                self.enforced = []

            def plan_topic(self, _term, _excerpt, enforce_kind=None):
                self.enforced.append(enforce_kind)
                return {"kind": enforce_kind or "COMPARE", "items": ITEMS}

        nexus = ChartNexus()
        plan = table_chart.plan_topic_with_table(nexus, "Quarterly revenue", "excerpt", ROW_MAJOR_TABLE)
        self.assertEqual(plan["kind"], "CURVE")
        self.assertEqual(nexus.enforced, ["CURVE"])

    def test_curve_svg_uses_table_labels_and_values_not_generic_calculus(self):
        svg = render.svg_for_uncached(
            "CURVE",
            "Quarterly revenue and cost",
            ITEMS,
            meta={"table": ROW_MAJOR_TABLE, "theme": "general"},
        ).decode()
        self.assertIn("Revenue", svg)
        self.assertIn("Cost", svg)
        self.assertIn("120→168", svg)
        self.assertIn("Q1", svg)
        self.assertNotIn("f(x)", svg)
        self.assertNotIn("F(b)", svg)

    def test_unplottable_table_never_uses_generic_curve(self):
        self.assertEqual(table_chart.kind_for_table("CURVE", UNPLOTTABLE_TABLE), "FLOW")
        self.assertIsNone(table_chart.chart_data(UNPLOTTABLE_TABLE))

    def test_frozen_two_column_and_single_row_column_major_tables_remain_chartable(self):
        latency = {
            "title": "Latency",
            "header": ["Month", "Latency ms"],
            "rows": [["Jan", "180"], ["Feb", "165"], ["Mar", "142"]],
        }
        frozen = render._freeze({"table": latency})[0][1]
        data = table_chart.chart_data(frozen)
        self.assertIsNotNone(data)
        self.assertEqual(data["series"][0]["values"], [180.0, 165.0, 142.0])

        one_series = {
            "title": "Annual revenue",
            "header": ["Metric", "2023", "2024"],
            "rows": [["Revenue", "120", "150"]],
        }
        data = table_chart.chart_data(one_series)
        self.assertIsNotNone(data)
        self.assertEqual(data["orientation"], "column-major")
        self.assertEqual(data["series"][0]["values"], [120.0, 150.0])

    def test_pure_object_curve_uses_real_table_series(self):
        svg = render.pure_object_svg(
            "CURVE",
            "Quarterly revenue and cost",
            ITEMS,
            meta={"table": ROW_MAJOR_TABLE, "theme": "general"},
        ).decode()
        self.assertIn("120→168", svg)
        self.assertNotIn("f(x)", svg)
        self.assertNotIn("area", svg)

    def test_unplottable_compare_failure_retries_as_flow(self):
        class FlakyNexus:
            def __init__(self):
                self.enforced = []

            def plan_topic(self, _term, _excerpt, enforce_kind=None):
                self.enforced.append(enforce_kind)
                if enforce_kind is None:
                    raise ValueError("Expected 2–2 items for COMPARE")
                return {"kind": enforce_kind, "items": []}

        nexus = FlakyNexus()
        plan = table_chart.plan_topic_with_table(nexus, "Features", "excerpt", UNPLOTTABLE_TABLE)
        self.assertEqual(plan["kind"], "FLOW")
        self.assertEqual(nexus.enforced, [None, "FLOW"])

    def test_ask_diagram_uses_table_chart_meta(self):
        obj = ask._compile_diagram_plan(
            "Quarterly revenue and cost",
            {"kind": "FLOW", "theme": "general", "subtitle": "table trend", "items": ITEMS},
            table=ROW_MAJOR_TABLE,
        )
        self.assertEqual(obj["kind"], "CURVE")
        self.assertIn("Revenue", obj["svg_inline"])
        self.assertIn("120→168", obj["svg_inline"])
        self.assertNotIn("f(x)", obj["svg_inline"])

    def test_analyze_forces_chartable_table_to_curve_with_table_meta(self):
        paragraph = {
            "id": "t-0",
            "text": "Quarterly results",
            "top": 0,
            "height": 140,
            "in_viewport": True,
            "table": ROW_MAJOR_TABLE,
        }
        result = decision.analyze_article([paragraph], margin_px=360, max_slots=1, nexus=FlowTableNexus())
        diagram = result["diagrams"][0]
        self.assertEqual(diagram["kind"], "CURVE")
        self.assertEqual(diagram["meta"]["table"], ROW_MAJOR_TABLE)
        self.assertIn("Revenue", diagram["svg"])
        self.assertIn("120→168", diagram["svg"])
        self.assertNotIn("f(x)", diagram["svg"])


if __name__ == "__main__":
    unittest.main()
