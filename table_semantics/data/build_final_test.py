"""Build the reserved final public-table test set.

These cases were added after model development on real_holdout.json.  They are
small public-data excerpts/adaptations chosen to cover the same semantic risks
without being used for iterative debugging or hyperparameter selection.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from table_semantics.data.build_real_holdout import DATE_META, TEXT_META, make_case, meta

OUT = Path(__file__).with_name("final_test.json")


def build() -> List[Dict[str, Any]]:
    cases = []
    pop23 = meta("count", "count", "millions", "population_stock", time_granularity="year", time_value="2023")
    pop24 = meta("count", "count", "millions", "population_stock", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "final_world_bank_population", "Population, selected economies", "https://data.worldbank.org/indicator/SP.POP.TOTL",
        ["Germany", "France", "Italy", "Poland"],
        [[83.29, 68.55, 58.98, 36.69], [83.52, 68.78, 58.96, 36.56]],
        ["Economy", "2023 population (millions)", "2024 population (millions)"], [pop23, pop24],
        notes="World Bank SP.POP.TOTL values rounded to millions.",
    ))

    gdp_bn = meta("currency", "currency", "USD billions", "gdp_nominal", time_granularity="year", time_value="2024")
    gdp_mn = meta("currency", "currency", "USD millions", "gdp_nominal", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "final_world_bank_gdp_scales", "GDP in two convertible currency scales", "https://data.worldbank.org/indicator/NY.GDP.MKTP.CD",
        ["Mexico", "Canada", "Spain", "Australia"],
        [[1830.489, 2270.076, 1725.672, 1757.022], [1830489, 2270076, 1725672, 1757022]],
        ["Economy", "2024 GDP (USD billions)", "2024 GDP (USD millions)"], [gdp_bn, gdp_mn],
        notes="World Bank NY.GDP.MKTP.CD values expressed once in billions and once in convertible millions.",
    ))

    inflation = meta("percent", "percent", "%", "inflation_rate", time_granularity="year", time_value="2024", base="consumer_prices")
    unemployment = meta("percent", "percent", "%", "unemployment_rate", time_granularity="year", time_value="2024", base="labor_force")
    cases.append(make_case(
        "final_inflation_unemployment", "Inflation and unemployment rates", "https://data.worldbank.org/",
        ["Germany", "France", "Italy", "Spain"],
        [[2.26, 2.0, 0.98, 2.77], [3.36, 7.44, 6.5, 11.34]],
        ["Economy", "2024 inflation, consumer prices (%)", "2024 unemployment rate (%)"], [inflation, unemployment],
        notes="World Bank 2024 inflation and unemployment series, rounded to two decimals.",
    ))

    co2_total = meta("mass", "mass", "kt", "co2_total", time_granularity="year", time_value="2022")
    co2_pc = meta("mass", "mass", "metric tons per person", "co2_per_capita", time_granularity="year", time_value="2022")
    cases.append(make_case(
        "final_co2_total_percapita", "CO2 emissions, total and per person", "https://data.worldbank.org/indicator/EN.ATM.CO2E.PC",
        ["United States", "China", "India", "Sweden"],
        [[5000000, 11400000, 2900000, 37000], [14.42, 8.86, 1.97, 3.6]],
        ["Economy", "2022 CO2 emissions (kt)", "2022 CO2 per person (metric tons)"], [co2_total, co2_pc],
        notes="Per-capita values are World Bank 2022 figures; total emissions are rounded public-table values for the semantic level-versus-rate case.",
    ))

    beds_count = meta("count", "count", "count", "hospital_capacity", time_granularity="year", time_value="2023")
    beds_rate = meta("rate", "rate", "per 1k people", "hospital_capacity_rate", time_granularity="year", time_value="2023")
    beds_count_latest = dict(beds_count); beds_count_latest["time_granularity"] = "none"; beds_count_latest["time_value"] = ""
    beds_rate_latest = dict(beds_rate); beds_rate_latest["time_granularity"] = "none"; beds_rate_latest["time_value"] = ""
    cases.append(make_case(
        "final_hospital_beds_rate", "Hospital beds: levels and rates", "https://www.oecd.org/en/data/indicators/hospital-beds.html",
        ["Japan", "Germany", "United States", "Mexico"],
        [[1558000, 638050, 919670, 130940], [12.5, 7.55, 2.68, 1.01]],
        ["Country", "Hospital beds (count)", "Hospital beds per 1k people"], [beds_count_latest, beds_rate_latest],
        notes="Counts are 2023 public compiled values; rates are latest OECD/World Bank values (nearest year), so the semantic target is level versus rate rather than temporal alignment.",
    ))

    gold = meta("count", "count", "count", "medal_count", time_granularity="year", time_value="2022")
    silver = dict(gold)
    bronze = dict(gold)
    total = dict(gold); total["is_aggregate"] = True; total["metric_id"] = "medal_total"
    cases.append(make_case(
        "final_commonwealth_medals", "Commonwealth Games medal excerpt", "https://thecgf.com/results/games/birmingham-2022/medals",
        ["Australia", "England", "Canada", "India"],
        [[67, 57, 26, 22], [57, 66, 32, 16], [54, 53, 34, 23], [178, 176, 92, 61]],
        ["Country", "Gold medals", "Silver medals", "Bronze medals", "Total medals"], [gold, silver, bronze, total],
    ))

    rev_q = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="quarter", time_value="q3 2024")
    rev_y = meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2024")
    cases.append(make_case(
        "final_quarter_year_sales", "Microsoft quarterly and annual segment revenue", "https://www.sec.gov/Archives/edgar/data/789019/000095017024048268/msft-ex99_1.htm",
        ["Productivity and Business Processes", "Intelligent Cloud", "More Personal Computing", "Total"],
        [[19570, 26708, 15580, 61858], [77728, 105362, 62032, 245122]],
        ["Segment", "Q3 FY2024 revenue (USD millions)", "FY 2024 revenue (USD millions)"], [rev_q, rev_y],
        row_roles=["data", "data", "data", "total"],
        notes="Exact Microsoft Q3 FY2024 segment revenue beside exact FY2024 segment revenue from public Microsoft/SEC tables.",
    ))

    same15 = meta("index", "index", "index", "rent_index", time_granularity="year", time_value="2024", base="2015=100")
    diff20 = meta("index", "index", "index", "rent_index", time_granularity="year", time_value="2024", base="2020=100")
    cases.append(make_case(
        "final_rent_index_bases", "OECD rent indexes with unequal base years", "https://www.oecd.org/en/data/indicators/housing-prices.html",
        ["Finland", "Canada", "France"],
        [[118.0, 133.4, 108.1], [107.3, 124.6, 107.0]],
        ["Country", "2024-Q4 rent index (2015=100)", "2024-Q4 rent index (2020=100)"], [same15, diff20],
        notes="OECD rent-price index values use base 2015=100; the second column is the same public series transparently rebased to average 2020=100 to test base-period mismatch.",
    ))

    month_a = meta("count", "count", "count", "visitor_flow", time_granularity="month", time_value="jan 2024")
    month_b = meta("count", "count", "count", "visitor_flow", time_granularity="month", time_value="feb 2024")
    month_c = meta("count", "count", "count", "visitor_flow", time_granularity="month", time_value="mar 2024")
    cases.append(make_case(
        "final_museum_visitors_months", "Qatar museum visits by month", "https://static.qm.org.qa/media/documents/Qatar-Museums_OpenData.pdf",
        ["Museum of Islamic Art", "Mathaf: Arab Museum of Modern Art", "National Museum of Qatar", "3-2-1 Qatar Olympic and Sports Museum"],
        [[35623, 2509, 49130, 10232], [36257, 3507, 48998, 10096], [19122, 2176, 25319, 8974]],
        ["Museum", "Jan 2024 visitors", "Feb 2024 visitors", "Mar 2024 visitors"], [month_a, month_b, month_c],
        notes="Exact January-March 2024 visits from Qatar Museums open data.",
    ))

    valid_share = meta("percent", "percent", "%", "election_share", base="valid_votes")
    registered_share = meta("percent", "percent", "%", "registration_share", base="registered_voters")
    cases.append(make_case(
        "final_referendum_vote_turnout", "EU referendum vote share and turnout", "https://www.electoralcommission.org.uk/sites/default/files/2019-07/EU-referendum-result-data.csv",
        ["Birmingham", "Manchester", "City of Edinburgh"],
        [[50.42, 39.64, 25.56], [63.81, 59.77, 72.96]],
        ["Counting area", "Leave share of valid votes (%)", "Turnout of electorate (%)"], [valid_share, registered_share],
        notes="Exact Electoral Commission 2016 EU referendum counting-area percentages.",
    ))

    cases.append(make_case(
        "final_sales_subtotal_rows", "Alphabet revenue disaggregation with subtotals", "https://www.sec.gov/Archives/edgar/data/1652044/000165204425000014/goog-20241231.htm",
        ["Google Search & other", "YouTube ads", "Google Network", "Google advertising", "Google subscriptions, platforms, and devices", "Google Services total", "Google Cloud", "Other Bets", "Hedging gains", "Total revenues"],
        [[198084, 36147, 30359, 264590, 40340, 304930, 43229, 1648, 211, 350018], [175033, 31510, 31312, 237855, 34688, 272543, 33088, 1527, 236, 307394]],
        ["Revenue type", "2024 revenue (USD millions)", "2023 revenue (USD millions)"], [meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2024"), meta("currency", "currency", "USD millions", "financial_flow", time_granularity="year", time_value="2023")],
        row_roles=["data", "data", "data", "subtotal", "data", "subtotal", "data", "data", "data", "total"],
        notes="Exact Alphabet 2024 Form 10-K revenue table rows; Google advertising and Google Services total are nested subtotals.",
    ))
    # Nested aggregates are not peer comparisons merely because both rows carry
    # the same subtotal role: Google advertising is part of Google Services
    # total.  The generic role-only pair rule cannot express that part-whole
    # relation, so this manually audited case overrides those two row pairs.
    alphabet_case = cases[-1]
    for pair in alphabet_case["labels"]["pairs"]:
        if pair["kind"] == "column_rows" and pair["items"] == [3, 5]:
            pair["fair"] = False
            pair["override_reason"] = "nested_part_whole_subtotals"

    temp = meta("temperature", "temperature", "°C", "temperature", time_granularity="month", time_value="jul")
    rain = meta("distance", "distance", "mm", "rainfall", time_granularity="month", time_value="jul")
    cases.append(make_case(
        "final_climate_temperature_rain", "July temperature and rainfall", "https://citybymonth.com/months/july/",
        ["Madrid", "Tokyo", "Paris", "London"],
        [[33.3, 29.9, 25.7, 23.6], [9.2, 156.2, 59.4, 43.1]],
        ["City", "July mean daily high temperature (°C)", "July rainfall (mm)"], [temp, rain],
        notes="1991-2020 climate-normal table values compiled from public meteorological normals.",
    ))
    return cases


def main() -> int:
    payload = {
        "schema_version": 1,
        "description": "Reserved final public-table semantic test set; not used for model debugging or hyperparameter selection. One post-first-pass manual truth-label audit is documented in the report and builder.",
        "cases": build(),
    }
    OUT.write_text(json.dumps(payload, indent=2))
    print(f"wrote {OUT} cases={len(payload['cases'])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
