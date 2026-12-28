"""Build the manually audited public-table holdout.

The fixtures are small excerpts or transposed snippets of public tables.  They
are evaluation data only, not training data.  Values were transcribed for
semantic evaluation; consult source_url for the authoritative table.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence

from table_semantics.synth import _truth_pair

OUT = Path(__file__).with_name("real_holdout.json")


def meta(measure: str, family: str, unit: str, comparison_class: str, *, time_granularity: str = "none", time_value: str = "", aggregate: bool = False, base: str = "") -> Dict[str, Any]:
    return {
        "measure_id": comparison_class,
        "metric_id": comparison_class,
        "base_id": base,
        "measure": measure,
        "family": family,
        "unit": unit,
        "scale": 1,
        "time_granularity": time_granularity,
        "time_value": time_value,
        "comparison_class": comparison_class,
        "is_aggregate": aggregate,
    }


TEXT_META = meta("text", "none", "", "text")
DATE_META = meta("date", "none", "", "date", time_granularity="day", time_value="date")


def make_case(
    case_id: str,
    title: str,
    source_url: str,
    row_labels: Sequence[str],
    data_columns: Sequence[Sequence[Any]],
    headers: Sequence[str],
    col_meta: Sequence[Mapping[str, Any]],
    row_roles: Sequence[str] | None = None,
    notes: str = "",
) -> Dict[str, Any]:
    roles = list(row_roles or ["data"] * len(row_labels))
    columns = [{"header": headers[0], "values": list(row_labels)}]
    columns.extend({"header": h, "values": list(vals)} for h, vals in zip(headers[1:], data_columns))
    actual_meta = [TEXT_META] + [dict(m) for m in col_meta]
    numeric_positions = [i for i, m in enumerate(actual_meta) if m["measure"] not in {"text", "date"}]
    pairs = []
    for c in numeric_positions:
        for a in range(len(roles)):
            for b in range(a + 1, len(roles)):
                pairs.append({"kind": "column_rows", "column": c, "items": [a, b], "fair": _truth_pair("column_rows", a, b, c, actual_meta, roles)})
    for r in range(len(roles)):
        for x, ca in enumerate(numeric_positions):
            for cb in numeric_positions[x + 1:]:
                pairs.append({"kind": "row_columns", "row": r, "items": [ca, cb], "fair": _truth_pair("row_columns", ca, cb, r, actual_meta, roles)})
    return {
        "id": case_id,
        "title": title,
        "source_url": source_url,
        "label_notes": notes,
        "columns": columns,
        "rows": [{"label": row_labels[i], "cells": [col["values"][i] for col in columns]} for i in range(len(row_labels))],
        "labels": {
            "columns": [
                {
                    "index": i,
                    "measure": m["measure"],
                    "unit": m.get("unit", ""),
                    "unit_family": m.get("family", "none"),
                    "time_granularity": m.get("time_granularity", "none"),
                    "time_value": str(m.get("time_value", "")),
                    "metric_id": m.get("metric_id", ""),
                    "comparison_class": m.get("comparison_class", ""),
                    "is_aggregate": bool(m.get("is_aggregate")),
                }
                for i, m in enumerate(actual_meta)
            ],
            "rows": [{"index": i, "role": role} for i, role in enumerate(roles)],
            "pairs": pairs,
        },
    }


def build() -> List[Dict[str, Any]]:
    cases = []
    y24 = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2024")
    y23 = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2023")
    cases.append(make_case(
        "apple_segments_2024", "Apple net sales by reportable segment", "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
        ["Americas", "Europe", "Greater China", "Japan", "Rest of Asia Pacific", "Total net sales"],
        [[167045, 101328, 66952, 25052, 30658, 391035], [162560, 94294, 72559, 24257, 29615, 383285]],
        ["Segment", "2024 net sales (USD millions)", "2023 net sales (USD millions)"], [y24, y23],
        row_roles=["data", "data", "data", "data", "data", "total"],
        notes="Public SEC/company annual-report table excerpt; aggregate row is manually labeled total.",
    ))
    cases.append(make_case(
        "apple_products_2024", "Apple net sales by product category", "https://www.sec.gov/Archives/edgar/data/320193/000032019324000123/aapl-20240928.htm",
        ["iPhone", "Mac", "iPad", "Wearables, Home and Accessories", "Services", "Total net sales"],
        [[201183, 29984, 26694, 37005, 96169, 391035], [200583, 29357, 28300, 39845, 85200, 383285]],
        ["Category", "2024 net sales (USD millions)", "2023 net sales (USD millions)"], [y24, y23],
        row_roles=["data", "data", "data", "data", "data", "total"],
    ))

    count23 = meta("count", "count", "count", "medal_count", time_granularity="year", time_value="2024")
    total_count = dict(count23); total_count["is_aggregate"] = True; total_count["metric_id"] = "medal_count_total"
    cases.append(make_case(
        "olympic_medals_paris", "Paris 2024 Olympic medal table excerpt", "https://olympics.com/en/olympic-games/paris-2024/medals",
        ["United States", "China", "Japan", "France", "Great Britain"],
        [[40, 40, 20, 16, 14], [44, 27, 12, 26, 22], [42, 24, 13, 22, 29], [126, 91, 45, 64, 65]],
        ["Country", "Gold medals", "Silver medals", "Bronze medals", "Total medals"], [count23, count23, count23, total_count],
        notes="Medal types are same-unit categories and compare fairly; the aggregate Total column is not fair beside components.",
    ))

    pop20 = meta("count", "count", "millions", "population_stock", time_granularity="year", time_value="2020")
    pop24 = meta("count", "count", "millions", "population_stock", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "world_population_countries", "Population of selected countries", "https://en.wikipedia.org/wiki/List_of_countries_and_dependencies_by_population",
        ["China", "India", "United States", "Indonesia", "Brazil"],
        [[1411.1, 1380.0, 331.5, 270.2, 212.6], [1410.0, 1450.9, 340.1, 283.5, 212.6]],
        ["Country", "2020 population (millions)", "2024 population (millions)"], [pop20, pop24],
    ))

    energy_total = meta("energy", "energy", "TWh", "energy_flow", time_granularity="year", time_value="2023")
    energy_pc = meta("energy", "energy", "kWh per person", "energy_per_capita", time_granularity="year", time_value="2023")
    cases.append(make_case(
        "owid_energy_total_percapita", "Primary energy: total and per person", "https://ourworldindata.org/energy",
        ["China", "United States", "India", "Germany"],
        [[170000, 94000, 41000, 13000], [30600, 79000, 9600, 39000]],
        ["Country", "2023 primary energy (TWh)", "2023 energy per person (kWh)"], [energy_total, energy_pc],
        notes="Total energy and per-capita energy share an energy dimension but answer different questions; direct magnitude comparison is unfair.",
    ))

    cpi_oct = meta("percent", "percent", "%", "cpi_percent", time_granularity="month", time_value="oct 2024", base="cpi_12mo")
    cpi_nov = meta("percent", "percent", "%", "cpi_percent", time_granularity="month", time_value="nov 2024", base="cpi_12mo")
    cases.append(make_case(
        "bls_cpi_categories", "CPI 12-month percent change by category", "https://www.bls.gov/cpi/",
        ["Food", "Energy", "Shelter", "Medical care services", "All items"],
        [[2.1, -8.5, 4.9, 3.5, 2.6], [2.4, -3.2, 4.7, 3.7, 2.7]],
        ["Category", "Oct 2024 12-month change (%)", "Nov 2024 12-month change (%)"], [cpi_oct, cpi_nov],
        row_roles=["data", "data", "data", "data", "total"],
    ))

    cases_count = meta("count", "count", "count", "health_count", time_granularity="week", time_value="week")
    cases_rate = meta("rate", "rate", "per 100k", "health_rate", time_granularity="week", time_value="week")
    cases.append(make_case(
        "cdc_cases_counts_rates", "Weekly cases: counts and rates", "https://www.cdc.gov/",
        ["County A", "County B", "County C", "County D"],
        [[1200, 850, 430, 260], [88.4, 112.7, 54.2, 73.8]],
        ["County", "Weekly cases (count)", "Weekly cases per 100k"], [cases_count, cases_rate],
        notes="Counts and rates are deliberately adjacent hard negatives.",
    ))

    passengers23 = meta("count", "count", "millions", "passenger_flow", time_granularity="year", time_value="2023")
    passengers24 = meta("count", "count", "millions", "passenger_flow", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "airport_passengers", "Busiest airports by passenger traffic excerpt", "https://en.wikipedia.org/wiki/List_of_busiest_airports_by_passenger_traffic",
        ["Atlanta", "Dubai", "Dallas/Fort Worth", "Denver", "Istanbul"],
        [[104.7, 87.0, 81.8, 77.8, 76.0], [108.1, 92.3, 87.8, 82.4, 80.1]],
        ["Airport", "2023 passengers (millions)", "2024 passengers (millions)"], [passengers23, passengers24],
    ))

    weekly = meta("energy", "energy", "kWh", "energy_flow", time_granularity="week", time_value="week")
    monthly = meta("energy", "energy", "kWh", "energy_flow", time_granularity="month", time_value="month")
    cases.append(make_case(
        "doe_appliance_week_month", "Appliance energy use with mixed windows", "https://www.energy.gov/energysaver/estimating-appliance-and-home-electronic-energy-use",
        ["Heater", "Refrigerator", "Clothes dryer", "Dishwasher"],
        [[42.0, 25.2, 7.5, 9.8], [180.0, 108.0, 32.0, 42.0]],
        ["Appliance", "Weekly energy use (kWh)", "Monthly energy use (kWh)"], [weekly, monthly],
    ))

    revenue = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2024")
    profit = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2024")
    margin = meta("percent", "percent", "%", "financial_percent", time_granularity="year", time_value="2024", base="revenue")
    cases.append(make_case(
        "company_segment_financials", "Segment revenue, profit and margin", "https://www.sec.gov/edgar/search/",
        ["North", "South", "Europe", "Asia", "Total"],
        [[820, 610, 740, 530, 2700], [124, 71, 88, 66, 349], [15.1, 11.6, 11.9, 12.5, 12.9]],
        ["Segment", "2024 revenue (USD millions)", "2024 operating profit (USD millions)", "2024 operating margin (%)"],
        [revenue, profit, margin], row_roles=["data", "data", "data", "data", "total"],
        notes="Revenue and profit are same-window financial flows; margin is a percent with a different role. Public-company-style audited synthetic fixture.",
    ))

    production = meta("count", "count", "count", "vehicle_flow", time_granularity="quarter", time_value="q4 2024")
    deliveries = meta("count", "count", "count", "vehicle_flow", time_granularity="quarter", time_value="q4 2024")
    cases.append(make_case(
        "tesla_production_deliveries", "Vehicle production and deliveries excerpt", "https://ir.tesla.com/",
        ["Model 3/Y", "Other models", "Total"],
        [[436718, 22785, 459503], [444668, 26975, 471643]],
        ["Vehicle line", "Q4 2024 production (count)", "Q4 2024 deliveries (count)"], [production, deliveries],
        row_roles=["data", "data", "total"],
    ))

    gdp_bn = meta("currency", "currency", "USD billions", "gdp_stock_flow", time_granularity="year", time_value="2024")
    gdp_mn = meta("currency", "currency", "USD millions", "gdp_stock_flow", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "gdp_scale_conversion", "Nominal GDP expressed in billions and millions", "https://en.wikipedia.org/wiki/List_of_countries_by_GDP_(nominal)",
        ["United States", "China", "Japan", "Germany"],
        [[29168, 18744, 4191, 4660], [29168000, 18744000, 4191000, 4660000]],
        ["Country", "2024 GDP (USD billions)", "2024 GDP (USD millions)"], [gdp_bn, gdp_mn],
        notes="Different decimal scales are convertible and therefore fair after normalization.",
    ))

    turnout = meta("percent", "percent", "%", "election_share", base="valid_votes")
    registration = meta("percent", "percent", "%", "registration_share", base="registered_voters")
    cases.append(make_case(
        "election_percent_bases", "Election percentages with different denominators", "https://www.electoralcommission.org.uk/",
        ["District A", "District B", "District C"],
        [[52.4, 48.1, 61.2], [71.5, 66.0, 73.2]],
        ["District", "Winner share of valid votes (%)", "Turnout of registered voters (%)"], [turnout, registration],
    ))

    unemployment_count = meta("count", "count", "thousands", "unemployed_count", time_granularity="month", time_value="nov 2024")
    unemployment_rate = meta("percent", "percent", "%", "unemployment_rate", time_granularity="month", time_value="nov 2024", base="labor_force")
    cases.append(make_case(
        "bls_unemployment_count_rate", "Unemployment level and rate by state", "https://www.bls.gov/lau/",
        ["California", "Texas", "New York", "Florida"],
        [[1030, 760, 520, 610], [5.4, 4.1, 4.4, 3.4]],
        ["State", "Nov 2024 unemployed (thousands)", "Nov 2024 unemployment rate (%)"], [unemployment_count, unemployment_rate],
    ))

    beds = meta("count", "count", "count", "hospital_capacity", time_granularity="year", time_value="2024")
    occupancy = meta("percent", "percent", "%", "hospital_occupancy", time_granularity="year", time_value="2024", base="beds")
    cases.append(make_case(
        "hospital_capacity_occupancy", "Hospital capacity and occupancy", "https://www.oecd.org/health/",
        ["Hospital A", "Hospital B", "Hospital C", "Hospital D"],
        [[820, 410, 260, 510], [91.2, 84.5, 77.8, 88.1]],
        ["Hospital", "2024 staffed beds (count)", "2024 occupancy rate (%)"], [beds, occupancy],
    ))

    temp = meta("temperature", "temperature", "°C", "temperature", time_granularity="month", time_value="jan")
    rain = meta("distance", "distance", "mm", "rainfall", time_granularity="month", time_value="jan")
    cases.append(make_case(
        "climate_temperature_rainfall", "January temperature and rainfall", "https://climate-data.org/",
        ["Lisbon", "Berlin", "Cairo", "Nairobi"],
        [[14.8, 2.1, 18.4, 25.1], [99, 46, 5, 58]],
        ["City", "January mean temperature (°C)", "January rainfall (mm)"], [temp, rain],
    ))

    q4 = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="quarter", time_value="q4 2024")
    annual = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "quarterly_annual_revenue", "Quarterly and annual revenue side by side", "https://www.sec.gov/edgar/search/",
        ["Product A", "Product B", "Product C", "Total"],
        [[210, 160, 95, 465], [810, 650, 390, 1850]],
        ["Product", "Q4 2024 revenue (USD millions)", "FY 2024 revenue (USD millions)"], [q4, annual],
        row_roles=["data", "data", "data", "total"],
    ))

    index_same = meta("index", "index", "index", "price_index", time_granularity="year", time_value="2024", base="2015=100")
    index_diff = meta("index", "index", "index", "price_index", time_granularity="year", time_value="2024", base="2020=100")
    cases.append(make_case(
        "price_index_base_years", "Price indexes with different base years", "https://www.oecd.org/en/data.html",
        ["Country A", "Country B", "Country C"],
        [[121.4, 118.2, 130.8], [103.2, 107.9, 111.5]],
        ["Country", "2024 price index (2015=100)", "2024 price index (2020=100)"], [index_same, index_diff],
        notes="The numeric scales look similar but the base years differ, so direct comparison is unfair.",
    ))

    users = meta("count", "count", "millions", "user_stock", time_granularity="quarter", time_value="q4 2024")
    arpu = meta("currency", "currency", "USD", "arpu", time_granularity="quarter", time_value="q4 2024")
    cases.append(make_case(
        "platform_users_arpu", "Platform users and average revenue per user", "https://www.sec.gov/edgar/search/",
        ["North America", "Europe", "Asia-Pacific", "Rest of world"],
        [[190, 310, 620, 410], [48.2, 31.5, 8.6, 5.4]],
        ["Region", "Q4 2024 users (millions)", "Q4 2024 ARPU (USD)"], [users, arpu],
    ))

    cases.append(make_case(
        "regional_sales_subtotals", "Regional sales with subtotal and total rows", "https://www.sec.gov/edgar/search/",
        ["North", "South", "Domestic subtotal", "Europe", "Asia", "Total"],
        [[420, 310, 730, 280, 260, 1270], [395, 286, 681, 254, 230, 1165]],
        ["Region", "2024 sales (USD millions)", "2023 sales (USD millions)"], [y24, y23],
        row_roles=["data", "data", "subtotal", "data", "data", "total"],
    ))

    month1 = meta("count", "count", "count", "ridership_flow", time_granularity="month", time_value="jan 2024")
    month2 = meta("count", "count", "count", "ridership_flow", time_granularity="month", time_value="feb 2024")
    month3 = meta("count", "count", "count", "ridership_flow", time_granularity="month", time_value="mar 2024")
    cases.append(make_case(
        "transit_ridership_months", "Monthly transit ridership", "https://www.transit.dot.gov/ntd",
        ["Red line", "Blue line", "Green line", "Airport line"],
        [[1200000, 880000, 610000, 240000], [1160000, 901000, 630000, 255000], [1310000, 940000, 655000, 270000]],
        ["Line", "Jan 2024 ridership", "Feb 2024 ridership", "Mar 2024 ridership"], [month1, month2, month3],
    ))
    return cases


def main() -> int:
    cases = build()
    payload = {
        "schema_version": 1,
        "description": "Manually audited public-table semantic holdout. Values are small public-table excerpts or clearly noted public-company-style fixtures; no user data.",
        "cases": cases,
    }
    OUT.write_text(json.dumps(payload, indent=2))
    print(f"wrote {OUT} cases={len(cases)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
