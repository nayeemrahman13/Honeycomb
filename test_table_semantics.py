import json
import unittest
from pathlib import Path

from table_semantics import TinyTableModel, canonicalize_table, load_default_model
from table_semantics.core import column_features, extract_time_window, extract_unit, normalize_table, parse_number
from table_semantics.guard import assess_bar_rows


class TableParsingTests(unittest.TestCase):
    def test_parse_display_numbers(self):
        self.assertEqual(parse_number("$1,234.5"), 1234.5)
        self.assertEqual(parse_number("(42)"), -42.0)
        self.assertEqual(parse_number("2.5m"), 2500000.0)
        self.assertEqual(parse_number("17%"), 17.0)
        self.assertIsNone(parse_number("n/a"))

    def test_extracts_units_and_dates_conservatively(self):
        unit = extract_unit("2024 revenue (USD millions)")
        self.assertEqual(unit["family"], "currency")
        self.assertEqual(unit["scale"], 1e6)
        time = extract_time_window("Q4 2024 revenue")
        self.assertEqual(time["granularity"], "quarter")
        base_year = extract_time_window("2024 price index (2015=100)")
        self.assertEqual(base_year["granularity"], "year")
        self.assertEqual(base_year["value"], "2024")

    def test_normalizes_column_oriented_tables(self):
        table = normalize_table({"columns": [{"header": "Region", "values": ["North"]}, {"header": "Sales", "values": [10]}]})
        self.assertEqual(table["n_rows"], 1)
        self.assertEqual(table["rows"][0]["label"], "North")


class TinyModelRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = load_default_model()

    def pair(self, out, kind, fixed, items):
        key = "column" if kind == "column_rows" else "row"
        for pair in out["pairs"]:
            if pair["kind"] == kind and pair.get(key) == fixed and tuple(pair["items"]) == tuple(items):
                return pair
        self.fail(f"missing pair {kind} {fixed} {items}")

    def test_runtime_is_stdlib_json_and_scores_tables(self):
        artifact_path = Path(__file__).parent / "table_semantics" / "artifacts" / "table_semantics_model.json"
        artifact = json.loads(artifact_path.read_text())
        self.assertEqual(artifact["format_version"], 1)
        self.assertLess(artifact_path.stat().st_size, 100_000)
        table = {
            "title": "Sales by region",
            "columns": [
                {"header": "Region", "values": ["North", "South", "Total"]},
                {"header": "2024 sales (USD millions)", "values": [10, 20, 30]},
                {"header": "2023 sales (USD millions)", "values": [8, 18, 26]},
            ],
        }
        out = canonicalize_table(table, self.model)
        self.assertEqual(out["columns"][1]["measure"], "currency")
        self.assertEqual(out["rows"][2]["role"], "total")
        self.assertTrue(self.pair(out, "column_rows", 1, (0, 1))["fair"])
        self.assertFalse(self.pair(out, "column_rows", 1, (0, 2))["fair"])
        self.assertTrue(self.pair(out, "row_columns", 0, (1, 2))["fair"])

    def test_mixed_time_windows_are_suppressed(self):
        table = {
            "columns": [
                {"header": "Appliance", "values": ["Heater", "Fridge"]},
                {"header": "Weekly energy use (kWh)", "values": [42, 25]},
                {"header": "Monthly energy use (kWh)", "values": [180, 108]},
            ]
        }
        out = canonicalize_table(table, self.model)
        self.assertFalse(self.pair(out, "row_columns", 0, (1, 2))["fair"])

    def test_convertible_currency_scales_can_compare(self):
        table = {
            "columns": [
                {"header": "Country", "values": ["A", "B"]},
                {"header": "2024 GDP (USD billions)", "values": [10, 20]},
                {"header": "2024 GDP (USD millions)", "values": [10000, 20000]},
            ]
        }
        out = canonicalize_table(table, self.model)
        self.assertTrue(self.pair(out, "row_columns", 0, (1, 2))["fair"])

    def test_needed_pairs_limits_runtime_pair_scoring(self):
        rows = ["row%d" % i for i in range(100)]
        table = {
            "columns": [
                {"header": "Item", "values": rows},
                {"header": "Sales", "values": list(range(100))},
            ]
        }
        out = canonicalize_table(table, self.model, needed_pairs={("column_rows", 1, (0, 1))})
        self.assertEqual(len(out["pairs"]), 1)
        self.assertEqual(out["pairs"][0]["items"], [0, 1])


class StructuredGuardTests(unittest.TestCase):
    def test_mixed_source_columns_are_rejected(self):
        text = (
            "| Item | Sales (USD millions) | Margin (%) |\n"
            "|---|---:|---:|\n"
            "| North | 10 | 20 |\n"
            "| South | 20 | 25 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 25)], "USD millions", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_partial_structured_match_falls_back_and_catches_total(self):
        text = (
            "| Item | Total sales (USD millions) |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| South | 20 |\n"
            "| Total | 30 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20), ("Total", 999)], "USD millions", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "single_series")

    def test_equal_values_choose_a_fair_column_assignment(self):
        text = (
            "| Item | Margin (%) | Sales (USD millions) |\n"
            "|---|---:|---:|\n"
            "| North | 10 | 10 |\n"
            "| South | 25 | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_blank_unused_cells_do_not_block_equivalent_columns(self):
        text = (
            "| Item | Sales (USD millions) | Sales (USD millions) |\n"
            "|---|---:|---:|\n"
            "| North | 10 |  |\n"
            "| South |  | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_repeated_source_labels_do_not_count_as_covering_other_bars(self):
        text = (
            "| Item | Sales (USD millions) |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| North | 10 |\n"
            "\n"
            "| Item | Sales (USD millions) |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| South | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_structured_match_must_use_the_chart_unit(self):
        text = (
            "| Item | Margin (%) | Sales (USD millions) |\n"
            "|---|---:|---:|\n"
            "| North | 10 | 10 |\n"
            "| South | 25 | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 25)], "USD millions", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_sparse_cross_column_mixed_currencies_are_rejected(self):
        text = (
            "| Item | Sales (USD millions) | Sales (EUR millions) |\n"
            "|---|---:|---:|\n"
            "| North | 10 |  |\n"
            "| South |  | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_repeated_zero_candidates_still_check_explicit_units(self):
        headers = ["M%d (%%)" % i for i in range(7)]
        text = "| Item | " + " | ".join(headers) + " |\n"
        text += "|---|" + "---:|" * 7 + "\n"
        for label in ("North", "South", "East", "West"):
            text += "| %s | %s |\n" % (label, " | ".join(["0"] * 7))
        verdict = assess_bar_rows([(label, 0) for label in ("North", "South", "East", "West")], "USD millions", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_bare_column_header_does_not_conflict_with_table_wide_unit(self):
        text = (
            "USD millions\n\n"
            "| Item | Sales |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| South | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_blank_unused_cells_do_not_block_bare_equivalent_columns(self):
        text = (
            "| Item | Sales | Sales |\n"
            "|---|---:|---:|\n"
            "| North | 10 |  |\n"
            "| South |  | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_sparse_cross_column_unrecognized_units_are_not_assumed_equal(self):
        text = (
            "| Item | Distance (yards) | Distance (inches) |\n"
            "|---|---:|---:|\n"
            "| North | 10 |  |\n"
            "| South |  | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "value", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_explicit_caption_unit_must_match_chart_unit(self):
        text = (
            "EUR millions\n\n"
            "| Item | Sales |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| South | 20 |"
        )
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text)
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_guard_ignores_unrelated_prose_caption(self):
        source = """Margins rose to 20% this year.

| Item | Revenue |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", source)
        self.assertTrue(result["ok"])

    def test_guard_scale_only_caption_does_not_reject_currency(self):
        source = """Revenue (in millions)

| Item | Revenue |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", source)
        self.assertTrue(result["ok"])

    def test_guard_mixed_unit_caption_not_applied_to_all_columns(self):
        source = """Revenue in USD millions and headcount

| Item | Revenue | Headcount |
|---|---:|---:|
| North | 10 | 100 |
| South | 20 | 200 |"""
        result = assess_bar_rows([("North", 100), ("South", 200)], "headcount", source)
        self.assertTrue(result["ok"])

    def test_guard_currency_scale_spellings_are_equivalent(self):
        source = """| Item | Sales (USD mn) | Sales (USD millions) |
|---|---:|---:|
| North | 10 |  |
| South |  | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", source)
        self.assertTrue(result["ok"])

    def test_employees_in_yard_is_not_distance_feature(self):
        table = normalize_table({"header": ["Employees in yard"], "rows": [["10"], ["20"]]})
        features = column_features(table, 0)
        self.assertEqual(features["head_distance"], 0.0)

    def test_guard_per_yard_caption_does_not_supply_currency_unit(self):
        source = """Per yard

| Item | Price |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD per yard", source)
        self.assertTrue(result["ok"])

        mismatched = assess_bar_rows([("North", 10), ("South", 20)], "USD per foot", source)
        self.assertFalse(mismatched["ok"])

        missing_rate = assess_bar_rows([("North", 10), ("South", 20)], "USD", source)
        self.assertFalse(missing_rate["ok"])

        abbreviated = assess_bar_rows([("North", 10), ("South", 20)], "USD per yd", source)
        self.assertTrue(abbreviated["ok"])

    def test_guard_combines_currency_caption_with_rate_header(self):
        source = """USD per yard

| Item | Rate |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD per yard", source)
        self.assertTrue(result["ok"])
        mismatched = assess_bar_rows([("North", 10), ("South", 20)], "USD per foot", source)
        self.assertFalse(mismatched["ok"])

    def test_guard_combines_scaled_caption_with_rate_header(self):
        source = """USD millions

| Item | Price per yard |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD millions per yard", source)
        self.assertTrue(result["ok"])

    def test_guard_ab_test_heading_is_not_rate_denominator(self):
        source = """| Item | A/B test spend (USD) |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD", source)
        self.assertTrue(result["ok"])

    def test_guard_slash_and_per_scaled_denominators_are_equivalent(self):
        source = """| Item | Price (USD / million tokens) |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD per million tokens", source)
        self.assertTrue(result["ok"])

    def test_guard_currency_caption_does_not_relabel_growth_rate(self):
        source = """USD millions

| Item | Revenue | Growth rate |
|---|---:|---:|
| North | 10 | 5 |
| South | 20 | 8 |"""
        result = assess_bar_rows([("North", 5), ("South", 8)], "percent", source)
        self.assertTrue(result["ok"])
        mismatched = assess_bar_rows([("North", 5), ("South", 8)], "USD millions", source)
        self.assertFalse(mismatched["ok"])

    def test_guard_per_million_tokens_is_not_million_dollars(self):
        source = """| Item | Price (USD per million tokens) |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", source)
        self.assertFalse(result["ok"])
        correct = assess_bar_rows([("North", 10), ("South", 20)], "USD per million tokens", source)
        self.assertTrue(correct["ok"])

    def test_guard_per_yard_scale_is_enforced(self):
        source = """Millions per yard

| Item | Price |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "USD millions per yard", source)
        self.assertTrue(result["ok"])
        mismatched = assess_bar_rows([("North", 10), ("South", 20)], "USD per yard", source)
        self.assertFalse(mismatched["ok"])

    def test_guard_singular_yard_in_unit_parentheses_is_distance(self):
        source = """| Item | Distance (yard) | Distance (yd) |
|---|---:|---:|
| North | 10 |  |
| South |  | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "yards", source)
        self.assertTrue(result["ok"])

        mismatched = assess_bar_rows([("North", 10), ("South", 20)], "feet", source)
        self.assertFalse(mismatched["ok"])

    def test_guard_yard_waste_is_not_a_distance_unit(self):
        source = """Tons

| Item | Yard waste |
|---|---:|
| North | 10 |
| South | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "tons", source)
        self.assertTrue(result["ok"])

    def test_guard_yard_abbreviations_are_equivalent(self):
        source = """| Item | Distance (yards) | Distance (yd) |
|---|---:|---:|
| North | 10 |  |
| South |  | 20 |"""
        result = assess_bar_rows([("North", 10), ("South", 20)], "yards", source)
        self.assertTrue(result["ok"])

    def test_structured_table_object_rejects_mixed_units_without_markdown(self):
        table = {
            "title": "",
            "header": ["Item", "Sales (USD millions)", "Sales (EUR millions)"],
            "rows": [["North", "10", ""], ["South", "", "20"]],
        }
        visual_text = "Item  Sales (USD millions)  Sales (EUR millions)\nNorth  10\nSouth  20"
        unguarded = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", visual_text)
        self.assertTrue(unguarded["ok"])
        verdict = assess_bar_rows(
            [("North", 10), ("South", 20)],
            "USD millions",
            visual_text,
            tables=[table],
        )
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")

    def test_structured_table_object_accepts_same_unit_series(self):
        table = {
            "title": "",
            "header": ["Item", "Sales (USD millions)"],
            "rows": [["North", "10"], ["South", "20"]],
        }
        verdict = assess_bar_rows(
            [("North", 10), ("South", 20)],
            "USD millions",
            "North 10\nSouth 20",
            tables=[table],
        )
        self.assertTrue(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")


    def test_duplicate_table_object_inherits_visible_ocr_caption(self):
        table = {
            "title": "",
            "header": ["Item", "Sales"],
            "rows": [["North", "10"], ["South", "20"]],
        }
        text = (
            "EUR millions\n\n"
            "| Item | Sales |\n"
            "|---|---:|\n"
            "| North | 10 |\n"
            "| South | 20 |"
        )
        unguarded = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", "", tables=[table])
        self.assertTrue(unguarded["ok"])
        verdict = assess_bar_rows([("North", 10), ("South", 20)], "USD millions", text, tables=[table])
        self.assertFalse(verdict["ok"])
        self.assertEqual(verdict["mode"], "structured_table")


if __name__ == "__main__":
    unittest.main()
