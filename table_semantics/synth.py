"""Synthetic public-domain-style table generator for table-semantics training.

The generator creates the table and its semantic ground truth together.  No
user data is used.  The tables intentionally include hard negatives: totals,
subtotals, mixed units, mixed time windows, rates beside counts, and two
currency measures that must not be charted as one series.
"""

from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Mapping, Sequence, Tuple

from .core import parse_number

REGIONS = ["North", "South", "East", "West", "Central", "Coastal", "Mountain", "Metro", "Rural", "Northwest"]
PRODUCTS = ["Alpha", "Beta", "Gamma", "Delta", "Epsilon", "Kappa", "Orion", "Vega", "Lyra", "Nova"]
HOSPITALS = ["Hospital A", "Hospital B", "Hospital C", "Clinic D", "Center E", "Hospital F"]
APPLIANCES = ["Heater", "Fridge", "Dryer", "Washer", "Oven", "Dishwasher", "Air conditioner", "Water heater"]
TEAMS = ["Team A", "Team B", "Team C", "Team D", "Team E", "Team F"]
COUNTRIES = ["Canada", "France", "Japan", "Brazil", "Kenya", "Spain", "India", "Norway"]
COMPANIES = ["Acme", "Beacon", "Cobalt", "Delta Co", "Evergreen", "Foxglove"]
YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025]

MEASURES = [
    {"id": "revenue", "name": "revenue", "measure": "currency", "comparison_class": "financial_flow", "family": "currency", "unit": "USD millions", "scale": 1e6, "low": 8, "high": 900},
    {"id": "profit", "name": "profit", "measure": "currency", "comparison_class": "financial_flow", "family": "currency", "unit": "USD millions", "scale": 1e6, "low": -20, "high": 140},
    {"id": "cost", "name": "cost", "measure": "currency", "comparison_class": "financial_flow", "family": "currency", "unit": "USD millions", "scale": 1e6, "low": 5, "high": 500},
    {"id": "population", "name": "population", "measure": "count", "comparison_class": "population_stock", "family": "count", "unit": "millions", "scale": 1e6, "low": 0.2, "high": 180},
    {"id": "employees", "name": "employees", "measure": "count", "comparison_class": "workforce_stock", "family": "count", "unit": "count", "scale": 1, "low": 20, "high": 9000},
    {"id": "cases", "name": "cases", "measure": "count", "comparison_class": "health_count", "family": "count", "unit": "count", "scale": 1, "low": 5, "high": 2400},
    {"id": "case_rate", "name": "cases per 100k", "measure": "rate", "comparison_class": "health_rate", "family": "rate", "unit": "per 100k", "scale": 1, "low": 0.5, "high": 500},
    {"id": "energy", "name": "energy use", "measure": "energy", "comparison_class": "energy_flow", "family": "energy", "unit": "kWh", "scale": 1, "low": 1, "high": 900},
    {"id": "emissions", "name": "emissions", "measure": "mass", "comparison_class": "emissions_mass", "family": "mass", "unit": "tons", "scale": 1, "low": 2, "high": 3000},
    {"id": "margin", "name": "margin", "measure": "percent", "comparison_class": "financial_percent", "family": "percent", "unit": "%", "scale": 1, "low": 2, "high": 48, "base": "revenue"},
    {"id": "share", "name": "share", "measure": "percent", "comparison_class": "share_percent", "family": "percent", "unit": "%", "scale": 1, "low": 5, "high": 80, "base": "market"},
    {"id": "growth", "name": "growth", "measure": "percent", "comparison_class": "growth_percent", "family": "percent", "unit": "%", "scale": 1, "low": -15, "high": 30, "base": "prior_year"},
    {"id": "index", "name": "price index", "measure": "index", "comparison_class": "price_index", "family": "index", "unit": "index", "scale": 1, "low": 70, "high": 180},
    {"id": "distance", "name": "distance", "measure": "distance", "comparison_class": "distance", "family": "distance", "unit": "km", "scale": 1, "low": 1, "high": 500},
    {"id": "duration", "name": "travel time", "measure": "duration", "comparison_class": "duration", "family": "duration", "unit": "minutes", "scale": 1, "low": 3, "high": 300},
    {"id": "gold_medals", "name": "gold medals", "measure": "count", "comparison_class": "medal_count", "family": "count", "unit": "count", "scale": 1, "low": 0, "high": 45},
    {"id": "silver_medals", "name": "silver medals", "measure": "count", "comparison_class": "medal_count", "family": "count", "unit": "count", "scale": 1, "low": 0, "high": 45},
    {"id": "bronze_medals", "name": "bronze medals", "measure": "count", "comparison_class": "medal_count", "family": "count", "unit": "count", "scale": 1, "low": 0, "high": 45},
    {"id": "production", "name": "production", "measure": "count", "comparison_class": "vehicle_flow", "family": "count", "unit": "count", "scale": 1, "low": 1000, "high": 500000},
    {"id": "deliveries", "name": "deliveries", "measure": "count", "comparison_class": "vehicle_flow", "family": "count", "unit": "count", "scale": 1, "low": 1000, "high": 500000},
    {"id": "energy_per_person", "name": "energy per person", "measure": "energy", "comparison_class": "energy_per_capita", "family": "energy", "unit": "kWh per person", "scale": 1, "low": 900, "high": 90000},
    {"id": "unemployed", "name": "unemployed", "measure": "count", "comparison_class": "unemployed_count", "family": "count", "unit": "thousands", "scale": 1000, "low": 40, "high": 1200},
    {"id": "passengers", "name": "passengers", "measure": "count", "comparison_class": "passenger_flow", "family": "count", "unit": "millions", "scale": 1000000, "low": 2, "high": 120},
    {"id": "winner_vote_share", "name": "winner share of valid votes", "measure": "percent", "comparison_class": "election_share", "family": "percent", "unit": "%", "scale": 1, "low": 35, "high": 75, "base": "valid_votes"},
    {"id": "turnout_registered", "name": "turnout of registered voters", "measure": "percent", "comparison_class": "registration_share", "family": "percent", "unit": "%", "scale": 1, "low": 45, "high": 90, "base": "registered_voters"},
    {"id": "price_index_2015", "name": "price index (2015=100)", "measure": "index", "comparison_class": "price_index", "family": "index", "unit": "index", "scale": 1, "low": 90, "high": 150, "base": "2015=100"},
    {"id": "price_index_2020", "name": "price index (2020=100)", "measure": "index", "comparison_class": "price_index", "family": "index", "unit": "index", "scale": 1, "low": 95, "high": 125, "base": "2020=100"},
    {"id": "temperature", "name": "mean temperature", "measure": "temperature", "comparison_class": "temperature", "family": "temperature", "unit": "°C", "scale": 1, "low": -10, "high": 38},
]


def _fmt(value: float, percent: bool = False, integer: bool = False) -> str:
    if integer:
        return f"{int(round(value)):,}"
    if abs(value) >= 100:
        return f"{value:,.0f}"
    if abs(value) >= 10:
        return f"{value:,.1f}"
    return f"{value:,.2f}" + ("%" if percent else "")


def _money(value: float) -> str:
    return f"${value:,.1f}"


def _entity_set(rng: random.Random) -> Tuple[str, List[str]]:
    kind, pool = rng.choice([
        ("regions", REGIONS), ("products", PRODUCTS), ("hospitals", HOSPITALS),
        ("appliances", APPLIANCES), ("teams", TEAMS), ("countries", COUNTRIES), ("companies", COMPANIES),
    ])
    n = min(len(pool), rng.randint(4, 8))
    return kind, rng.sample(pool, n)


def _time_header(rng: random.Random, measure: Mapping[str, Any], granularity: str, value: Any = None) -> str:
    name = measure["name"].title()
    unit = measure["unit"]
    unit_forms = [f"{name} ({unit})", f"{name}, {unit}", f"{name} in {unit}", name]
    head = rng.choice(unit_forms)
    if granularity == "year":
        return f"{value or rng.choice(YEARS)} {head}"
    if granularity == "quarter":
        q = value or f"Q{rng.randint(1, 4)} {rng.choice(YEARS)}"
        return f"{q} {head}"
    if granularity == "month":
        mon = value or rng.choice(["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]) + f" {rng.choice(YEARS)}"
        return f"{mon} {head}"
    if granularity == "week":
        return f"Weekly {head}" if value is None else f"Week {value} {head}"
    if granularity == "none":
        return head
    return f"{granularity.title()} {head}"


def _new_col(measure: Mapping[str, Any], granularity: str = "none", time_value: Any = None, *, variant: int = 0, base_id: str = "") -> Dict[str, Any]:
    return {
        "measure_id": measure["id"] + (f"_{variant}" if variant else ""),
        "metric_id": measure["id"] + (f"_{variant}" if variant else ""),
        "base_id": base_id or str(measure.get("base", "")),
        "name": measure["name"],
        "measure": measure["measure"],
        "comparison_class": measure.get("comparison_class", measure["id"]),
        "family": measure["family"],
        "unit": measure["unit"],
        "scale": measure["scale"],
        "time_granularity": granularity,
        "time_value": str(time_value or granularity if granularity != "none" else ""),
        "is_aggregate": bool(measure.get("is_aggregate")),
        "low": measure["low"],
        "high": measure["high"],
    }


def _value(rng: random.Random, meta: Mapping[str, Any], row_i: int) -> float:
    base = rng.uniform(float(meta["low"]), float(meta["high"]))
    wave = 1.0 + 0.06 * ((row_i * 37 + len(str(meta["measure_id"]))) % 5 - 2)
    return base * wave


def _display_value(rng: random.Random, meta: Mapping[str, Any], val: float) -> str:
    if meta["family"] == "currency":
        if rng.random() < 0.55:
            return _money(val)
        return _fmt(val)
    if meta["family"] == "percent":
        return _fmt(val, percent=rng.random() < 0.65)
    if meta["family"] in {"count"}:
        return _fmt(val, integer=meta["scale"] == 1)
    return _fmt(val)


def _roles_for_rows(rng: random.Random, n: int, *, totals: bool = True) -> List[str]:
    roles = ["data"] * n
    if totals and rng.random() < 0.68:
        if rng.random() < 0.35 and n >= 5:
            roles[rng.randrange(2, n)] = "subtotal"
        roles.append("total")
    elif rng.random() < 0.12:
        roles.append("average")
    elif rng.random() < 0.08:
        roles.append("note")
    return roles


def _row_label(role: str, rng: random.Random, i: int) -> str:
    if role == "total":
        return rng.choice(["Total", "Overall total", "All items"])
    if role == "subtotal":
        return rng.choice(["Subtotal", "Regional subtotal", "Sub-total"])
    if role == "average":
        return rng.choice(["Average", "Mean"])
    if role == "note":
        return rng.choice(["Note: preliminary", "Source note", "Excluding estimate"])
    return ""


def _make_numeric_columns(rng: random.Random, metas: Sequence[Mapping[str, Any]], row_count: int, roles: Sequence[str]) -> List[List[str]]:
    cols = []
    for meta in metas:
        vals = []
        for r in range(row_count):
            role = roles[r] if r < len(roles) else "data"
            if role == "note":
                vals.append(rng.choice(["—", "n/a", ""]))
            else:
                vals.append(_display_value(rng, meta, _value(rng, meta, r)))
        cols.append(vals)
    # Make total rows approximately plausible rather than random facts.
    numeric_metas = list(enumerate(metas))
    for col_pos, meta in numeric_metas:
        total_rows = [i for i, role in enumerate(roles) if role in {"total", "subtotal"}]
        for tr in total_rows:
            if meta["measure"] in {"count", "currency", "energy", "mass"} and roles[tr] == "total":
                data_vals = []
                for r, role in enumerate(roles[:row_count]):
                    if role == "data":
                        x = parse_number(cols[col_pos][r])
                        if x is not None:
                            data_vals.append(x)
                if data_vals:
                    cols[col_pos][tr] = _display_value(rng, meta, sum(data_vals))
            elif roles[tr] == "average":
                data_vals = [parse_number(cols[col_pos][r]) for r, role in enumerate(roles[:row_count]) if role == "data"]
                data_vals = [x for x in data_vals if x is not None]
                if data_vals:
                    cols[col_pos][tr] = _display_value(rng, meta, sum(data_vals) / len(data_vals))
    return cols


def _truth_pair(kind: str, a: int, b: int, fixed: int, col_meta: Sequence[Mapping[str, Any]], row_roles: Sequence[str]) -> bool:
    if kind == "column_rows":
        cm_a = cm_b = col_meta[fixed]
        role_a, role_b = row_roles[a], row_roles[b]
    else:
        cm_a, cm_b = col_meta[a], col_meta[b]
        role_a = role_b = row_roles[fixed]
    if cm_a["measure"] != cm_b["measure"] or cm_a["family"] != cm_b["family"]:
        return False
    if cm_a.get("comparison_class", cm_a["metric_id"]) != cm_b.get("comparison_class", cm_b["metric_id"]):
        return False
    if cm_a.get("base_id") != cm_b.get("base_id"):
        return False
    if kind == "row_columns" and bool(cm_a.get("is_aggregate")) != bool(cm_b.get("is_aggregate")):
        return False
    if role_a != role_b:
        return False
    if role_a in {"note"}:
        return False
    if kind == "row_columns":
        if cm_a["time_granularity"] != cm_b["time_granularity"]:
            return False
        # A trend may span different time values; mixed frequencies are not fair.
    return True


def _pair_labels(col_meta: Sequence[Mapping[str, Any]], row_roles: Sequence[str], numeric_col_offsets: Sequence[int]) -> List[Dict[str, Any]]:
    pairs = []
    n_rows = len(row_roles)
    for local_c, c_index in enumerate(numeric_col_offsets):
        for a in range(n_rows):
            for b in range(a + 1, n_rows):
                if row_roles[a] == "note" or row_roles[b] == "note":
                    continue
                pairs.append({
                    "kind": "column_rows", "column": c_index, "items": [a, b],
                    "fair": _truth_pair("column_rows", a, b, c_index, col_meta, row_roles),
                })
    for r in range(n_rows):
        if row_roles[r] == "note":
            continue
        for x, ca in enumerate(numeric_col_offsets):
            for cb in numeric_col_offsets[x + 1:]:
                pairs.append({
                    "kind": "row_columns", "row": r, "items": [ca, cb],
                    "fair": _truth_pair("row_columns", ca, cb, r, col_meta, row_roles),
                })
    return pairs


def generate_table(rng: random.Random, idx: int) -> Dict[str, Any]:
    template = rng.choice([
        "trend", "trend", "snapshot", "mixed_time", "mixed_measure", "mixed_units", "percent_bases", "date_column", "compatible_metrics", "compatible_metrics",
    ])
    entity_kind, entities = _entity_set(rng)
    measure_pool = list(MEASURES)
    primary = rng.choice(measure_pool)
    n_entities = len(entities)
    roles = _roles_for_rows(rng, n_entities)
    row_count = len(roles)
    row_labels = entities + [_row_label(role, rng, i) for i, role in enumerate(roles[n_entities:], start=n_entities)]
    while len(row_labels) < row_count:
        row_labels.append("")
    # For inserted subtotals, replace one entity label rather than appending out of order.
    if "subtotal" in roles:
        si = roles.index("subtotal")
        row_labels[si] = _row_label("subtotal", rng, si)
    col_meta: List[Dict[str, Any]] = [{
        "measure_id": "row_label", "metric_id": "row_label", "comparison_class": "text", "base_id": "", "measure": "text", "family": "none",
        "unit": "", "scale": 1, "time_granularity": "none", "time_value": "",
    }]
    headers = [entity_kind.title()]

    if template == "trend":
        years = sorted(rng.sample(YEARS, rng.randint(2, 4)))
        metas = [_new_col(primary, "year", y) for y in years]
    elif template == "snapshot":
        others = rng.sample([m for m in measure_pool if m["id"] != primary["id"]], rng.randint(1, 3))
        metas = [_new_col(primary, "year", rng.choice(YEARS))] + [_new_col(m, "year", rng.choice(YEARS)) for m in others]
    elif template == "mixed_time":
        gran_pairs = rng.choice([("week", "month"), ("month", "year"), ("day", "week"), ("quarter", "year")])
        metas = [_new_col(primary, gran_pairs[0]), _new_col(primary, gran_pairs[1])]
        if rng.random() < 0.5:
            metas.append(_new_col(primary, gran_pairs[0], variant=0))
    elif template == "mixed_measure":
        same_family = [m for m in measure_pool if m["family"] == primary["family"] and m["id"] != primary["id"]]
        other = rng.choice(same_family or [m for m in measure_pool if m["id"] != primary["id"]])
        year = rng.choice(YEARS)
        metas = [_new_col(primary, "year", year), _new_col(other, "year", year)]
        if rng.random() < 0.6:
            metas.append(_new_col(primary, "year", year + 1))
    elif template == "compatible_metrics":
        by_id = {m["id"]: m for m in measure_pool}
        group = rng.choice([
            ["gold_medals", "silver_medals", "bronze_medals"],
            ["production", "deliveries"],
            ["revenue", "profit", "cost"],
        ])
        year = rng.choice(YEARS)
        metas = [_new_col(by_id[mid], "year", year) for mid in group if mid in by_id]
        if rng.random() < 0.5 and group[0] == "gold_medals":
            total_measure = dict(metas[0])
            total_measure["name"] = "total medals"
            total_measure["is_aggregate"] = True
            total_measure["metric_id"] = "medal_count_total"
            total_measure["measure_id"] = "medal_count_total"
            metas.append(total_measure)
    elif template == "mixed_units":
        other = rng.choice([m for m in measure_pool if m["family"] != primary["family"]])
        year = rng.choice(YEARS)
        metas = [_new_col(primary, "year", year), _new_col(other, "year", year)]
        if primary["id"] != other["id"] and rng.random() < 0.4:
            metas.append(_new_col(primary, "year", year + 1))
    elif template == "percent_bases":
        percent_measures = [m for m in measure_pool if m["measure"] == "percent"]
        p = rng.choice(percent_measures)
        year = rng.choice(YEARS)
        metas = [_new_col(p, "year", year, base_id=p.get("base", "same"))]
        if rng.random() < 0.5:
            metas.append(_new_col(p, "year", year + 1, base_id=p.get("base", "same")))
        else:
            q = dict(p)
            q["name"] = rng.choice(["share", "margin", "growth"])
            metas.append(_new_col(q, "year", year, base_id="different_denominator"))
    else:  # date_column
        metas = [_new_col(primary, "year", rng.choice(YEARS))]
        if rng.random() < 0.5:
            metas.append(_new_col(primary, "year", rng.choice(YEARS) + 1))

    # Occasionally add explicit scale variants and aggregate total columns.  The
    # scale variants are fair after normalization; total columns are legitimate
    # on their own row axis but unfair when charted beside component columns.
    if len(metas) >= 2 and rng.random() < 0.18:
        base = dict(metas[0])
        if base["family"] in {"currency", "count", "energy", "mass", "distance"}:
            scaled = dict(base)
            if base["family"] == "currency":
                scaled["unit"] = "USD billions" if "million" in base["unit"] else base["unit"]
                scaled["scale"] = 1e9
            elif base["family"] == "count":
                scaled["unit"] = "thousands" if base["unit"] == "count" else base["unit"]
                scaled["scale"] = 1e3
            else:
                scaled["unit"] = base["unit"]
            scaled["metric_id"] = base["metric_id"]
            scaled["time_value"] = base["time_value"]
            metas.append(scaled)
    if len(metas) >= 2 and rng.random() < 0.24:
        total_measure = dict(metas[0])
        total_measure["name"] = "total " + total_measure["name"]
        total_measure["is_aggregate"] = True
        total_measure["metric_id"] = total_measure["metric_id"] + "_total"
        total_measure["measure_id"] = total_measure["measure_id"] + "_total"
        metas.append(total_measure)

    headers.extend(_time_header(rng, {"name": m["name"], "unit": m["unit"]}, m["time_granularity"], m["time_value"]) for m in metas)
    # Correct an accidental syntactic artifact: time_value is often a string like 'year';
    # explicit years are already clear enough for the feature extractor either way.
    numeric_cols = _make_numeric_columns(rng, metas, row_count, roles)
    columns = [{"header": headers[0], "values": row_labels[:row_count]}]
    for h, vals in zip(headers[1:], numeric_cols):
        columns.append({"header": h, "values": vals})

    if template == "date_column":
        date_col = rng.randrange(1, len(columns) + 1)
        date_vals = []
        for i in range(row_count):
            if roles[i] == "note":
                date_vals.append("")
            else:
                date_vals.append(f"{rng.choice(YEARS)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}")
        columns.insert(date_col, {"header": rng.choice(["Date", "Reporting date", "Period ending"]), "values": date_vals})
        col_meta.insert(date_col, {
            "measure_id": "date", "metric_id": "date", "base_id": "", "measure": "date", "family": "none",
            "unit": "", "scale": 1, "time_granularity": "day", "time_value": "date",
        })

    full_meta = col_meta + metas if len(col_meta) == 1 else []
    # Rebuild metadata in actual column order: first text col, then generated metas, with any inserted date column.
    actual_meta = []
    numeric_positions = []
    meta_iter = iter(metas)
    date_meta = None
    for c, col in enumerate(columns):
        h = col["header"].lower()
        if c == 0:
            actual_meta.append(col_meta[0])
        elif "date" in h or "period ending" in h:
            actual_meta.append({
                "measure_id": "date", "metric_id": "date", "base_id": "", "measure": "date", "family": "none",
                "unit": "", "scale": 1, "time_granularity": "day", "time_value": "date",
            })
        else:
            actual_meta.append(next(meta_iter))
            numeric_positions.append(c)

    labels = {
        "columns": [
            {
                "index": i,
                "measure": meta["measure"],
                "unit": meta.get("unit", ""),
                "unit_family": meta.get("family", "none"),
                "time_granularity": meta.get("time_granularity", "none"),
                "time_value": str(meta.get("time_value", "")),
                "metric_id": meta.get("metric_id", ""),
                "comparison_class": meta.get("comparison_class", meta.get("metric_id", "")),
                "is_aggregate": bool(meta.get("is_aggregate")),
            }
            for i, meta in enumerate(actual_meta)
        ],
        "rows": [{"index": i, "role": role} for i, role in enumerate(roles)],
        "pairs": _pair_labels(actual_meta, roles, numeric_positions),
    }
    return {
        "id": f"synthetic-{idx:06d}",
        "template": template,
        "title": f"{primary['name'].title()} by {entity_kind}",
        "columns": columns,
        "rows": [{"label": row_labels[i], "cells": [col["values"][i] for col in columns]} for i in range(row_count)],
        "labels": labels,
    }


def iter_dataset(n: int, seed: int = 13):
    rng = random.Random(seed)
    for i in range(n):
        yield generate_table(rng, i)


def generate_dataset(n: int, seed: int = 13) -> List[Dict[str, Any]]:
    return list(iter_dataset(n, seed))
