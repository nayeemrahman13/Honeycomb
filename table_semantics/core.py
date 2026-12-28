"""Shared table-semantics schema, parsing, features, and tiny-model inference.

The runtime in this module is intentionally stdlib-only.  Training uses
scikit-learn, but the exported artifact is a JSON linear model whose weights
are applied here without numpy or pickle files.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

TOKEN_RE = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
NUMBER_RE = re.compile(
    r"^\s*(?P<open>\()?"
    r"(?P<cur>[A-Z]{3}\s*)?[$€£¥]?\s*"
    r"(?P<num>[+-]?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.?\d+)"
    r"\s*(?P<scale>[kKmMbBtT])?"
    r"\s*(?P<pct>%|percent|percentage\s*points?|pp)?"
    r"\s*(?P<close>\))?\s*$"
)
ISO_DATE_RE = re.compile(r"\b(19|20)\d{2}(?:[-/](?:0?[1-9]|1[0-2])(?:[-/](?:0?[1-9]|[12]\d|3[01]))?)?\b")
YEAR_RE = re.compile(r"\b(19|20)\d{2}\b")
QUARTER_RE = re.compile(r"\b(?:q[1-4]\s*(?:'?\d{2,4})?|(?:'?\d{2,4}\s*)?q[1-4])\b", re.I)
MONTH_RE = re.compile(
    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?\s*(?:'?\d{2,4})?",
    re.I,
)
WEEK_RE = re.compile(r"\b(?:week|wk)\s*(?:ending\s*)?\d{0,2}\b", re.I)

MEASURE_LABELS = [
    "currency",
    "percent",
    "count",
    "rate",
    "duration",
    "energy",
    "mass",
    "distance",
    "index",
    "temperature",
    "generic_number",
    "date",
    "text",
]
ROW_ROLE_LABELS = ["data", "total", "subtotal", "average", "note"]

UNIT_WORDS = {
    "currency": ("usd", "dollar", "dollars", "eur", "euro", "euros", "gbp", "pound", "pounds", "$", "€", "£", "¥"),
    "percent": ("%", "percent", "percentage", "pct"),
    "energy": ("kwh", "mwh", "gwh", "twh", "joule", "joules", "btu", "therm"),
    "mass": ("kg", "kilogram", "kilograms", "ton", "tons", "tonne", "tonnes", "lb", "lbs", "pound"),
    "distance": ("km", "kilometer", "kilometers", "mile", "miles", "meter", "meters", "mm", "millimeter", "millimeters", "m", "ft", "feet", "yard", "yards", "yd", "inch", "inches"),
    "duration": ("minutes", "minute", "hours", "hour", "days", "day", "weeks", "week", "months", "month", "years", "year"),
    "temperature": ("°c", "°f", "celsius", "fahrenheit"),
}
SCALE_WORDS = {
    "thousand": 1e3,
    "thousands": 1e3,
    "million": 1e6,
    "millions": 1e6,
    "mn": 1e6,
    "billion": 1e9,
    "billions": 1e9,
    "bn": 1e9,
    "trillion": 1e12,
    "trillions": 1e12,
}
CURRENCY_SYMBOLS = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY"}

STOP_HEADER_TOKENS = {
    "in", "of", "the", "a", "an", "and", "or", "per", "by", "for", "to", "as", "at",
    "unit", "units", "value", "values", "total", "net", "gross", "fy", "year", "years",
    "q1", "q2", "q3", "q4", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept",
    "oct", "nov", "dec", "usd", "eur", "gbp", "million", "millions", "billion", "billions",
    "thousand", "thousands", "percent", "percentage", "pct", "pp", "kwh", "mwh", "gwh", "kg",
    "tons", "tonnes", "km", "miles", "count", "number", "rate", "share",
}


def tokens(text: str) -> List[str]:
    return TOKEN_RE.findall((text or "").lower())


def stable_hash(text: str) -> int:
    return int(hashlib.blake2s(text.encode("utf8"), digest_size=4).hexdigest(), 16)


def parse_number(value: Any) -> Optional[float]:
    """Parse a displayed numeric cell without applying percent/unit scaling."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if math.isfinite(float(value)) else None
    text = str(value).strip()
    if not text or text in {"—", "–", "-", "n/a", "N/A", "na", "NA"}:
        return None
    m = NUMBER_RE.match(text.replace("\u00a0", " "))
    if not m:
        return None
    if bool(m.group("open")) != bool(m.group("close")):
        return None
    try:
        number = float(m.group("num").replace(",", ""))
    except ValueError:
        return None
    if m.group("open"):
        number = -number
    scale = (m.group("scale") or "").lower()
    if scale == "k":
        number *= 1e3
    elif scale == "m":
        number *= 1e6
    elif scale == "b":
        number *= 1e9
    elif scale == "t":
        number *= 1e12
    return number


def is_date_like(text: str) -> bool:
    text = str(text or "")
    return bool(ISO_DATE_RE.search(text) or QUARTER_RE.search(text) or MONTH_RE.search(text) or WEEK_RE.search(text))


def extract_time_window(header: str) -> Dict[str, Any]:
    text = str(header or "")
    low = text.lower()
    text_no_base = re.sub(r"\b(?:19|20)\d{2}\s*=\s*100\b", " ", text)
    years = YEAR_RE.findall(text_no_base)
    explicit_years = re.findall(r"\b(?:19|20)\d{2}\b", text_no_base)
    granularity = "none"
    value = ""
    if QUARTER_RE.search(text):
        granularity = "quarter"
        value = re.sub(r"\s+", " ", QUARTER_RE.search(text).group(0).lower()).strip()
    elif MONTH_RE.search(text):
        granularity = "month"
        value = re.sub(r"\s+", " ", MONTH_RE.search(text).group(0).lower()).strip()
    elif WEEK_RE.search(text):
        granularity = "week"
        value = re.sub(r"\s+", " ", WEEK_RE.search(text).group(0).lower()).strip()
    elif len(set(explicit_years)) == 1:
        granularity = "year"
        value = explicit_years[0]
    elif len(set(explicit_years)) > 1 or re.search(r"\b(?:19|20)\d{2}\s*[-–—]\s*(?:'?\d{2}|(?:19|20)\d{2})\b", text):
        granularity = "multi_year"
        value = "/".join(sorted(set(explicit_years))) if explicit_years else "range"
    elif re.search(r"\b(?:daily|day)\b", low):
        granularity = "day"
        value = "day"
    elif re.search(r"\b(?:weekly|week)\b", low):
        granularity = "week"
        value = "week"
    elif re.search(r"\b(?:monthly|month)\b", low):
        granularity = "month"
        value = "month"
    elif re.search(r"\b(?:quarterly|quarter)\b", low):
        granularity = "quarter"
        value = "quarter"
    elif re.search(r"\b(?:annual|annually|yearly|year)\b", low):
        granularity = "year"
        value = "year"
    return {"granularity": granularity, "value": value, "explicit": granularity != "none"}


def extract_denominator(header: str) -> str:
    low = str(header or "").lower()
    if re.search(r"per\s+100\s*(?:k|000)", low):
        return "100k"
    if re.search(r"per\s+(?:capita|person|people)", low) or "per person" in low:
        return "person"
    m = re.search(r"\bper\s+((?:thousand|million|billion|trillion)\s+[a-z][a-z0-9_-]{0,24}|[a-z][a-z0-9_-]{0,24})", low)
    if m:
        return m.group(1)
    m = re.search(r"/\s*((?:thousand|million|billion|trillion)\s+[a-z][a-z0-9_-]{0,24}|[a-z][a-z0-9_-]{0,24})", str(header or ""))
    if m:
        return m.group(1)
    return ""


def extract_basis(header: str) -> str:
    low = str(header or "").lower()
    m = re.search(r"\b((?:19|20)\d{2})\s*=\s*100\b", low)
    if m:
        return "base_year_" + m.group(1)
    den = extract_denominator(header)
    if den:
        return "per_" + den
    for pattern in (
        r"\bof\s+(valid votes|registered voters|revenue|sales|labor force|beds|market|total)\b",
        r"\bshare\s+of\s+([a-z][a-z ]{2,32})",
        r"\bturnout\s+of\s+([a-z][a-z ]{2,32})",
    ):
        m = re.search(pattern, low)
        if m:
            return re.sub(r"\s+", "_", m.group(1).strip())
    return ""


def unit_token_present(word: str, low: str) -> bool:
    if word == "yard" and not re.search(r"[\(\[]\s*yard\s*[\)\]]", low):
        return False
    return bool(re.search(r"\b" + re.escape(word) + r"s?\b", low))


def extract_unit(header: str, values: Sequence[Any] = ()) -> Dict[str, Any]:
    """Extract a conservative displayed unit and its semantic family."""
    text = str(header or "")
    low = text.lower()
    family = "none"
    unit = ""
    scale = 1.0
    for symbol, code in CURRENCY_SYMBOLS.items():
        if symbol in text or any(symbol in str(v) for v in values[:8]):
            family, unit = "currency", code
            break
    if family == "none":
        for code in ("usd", "eur", "gbp", "jpy"):
            if re.search(r"\b" + code + r"\b", low):
                family, unit = "currency", code.upper()
                break
    if family == "none" and ("%" in text or re.search(r"\b(?:percent|percentage|pct)\b", low) or any("%" in str(v) for v in values[:8])):
        family, unit = "percent", "%"
    if family == "none" and re.search(r"(?:°\s?[cf]\b|\bcelsius\b|\bfahrenheit\b)", low):
        family, unit = "temperature", "°C" if "c" in low or "celsius" in low else "°F"
    if family == "none":
        for fam, words in UNIT_WORDS.items():
            if fam in {"currency", "percent"}:
                continue
            for word in words:
                if unit_token_present(word, low):
                    family, unit = fam, word.upper() if len(word) <= 3 else word
                    break
            if family != "none":
                break
    if family == "none":
        if re.search(r"\b(?:growth|increase|decrease)\s+rate\b", low):
            family, unit = "percent", "%"
        elif re.search(r"\b(?:rate|per\s+\w+|/\s*\w+)\b", low):
            family, unit = "rate", "rate"
        elif re.search(r"\b(?:count|number|people|users|customers|cases|units sold)\b", low):
            family, unit = "count", "count"
        elif re.search(r"\bindex\b", low):
            family, unit = "index", "index"
        elif re.search(r"\b(medals?|population|passengers|ridership|unemployed|employees|users|beds|production|deliveries|cases|people|customers)\b", low):
            family, unit = "count", "count"
    for word, mult in SCALE_WORDS.items():
        scale_match = None
        for match in re.finditer(r"\b" + re.escape(word) + r"\b", low):
            prefix = low[:match.start()].rstrip()
            if not re.search(r"(?:\bper|/)\s*$", prefix):
                scale_match = match
                break
        if scale_match:
            scale = mult
            if unit and unit not in {"count", "rate", "index", "%"}:
                unit = f"{unit} {word}"
            elif family == "none":
                family, unit = "count", f"count {word}"
            break
    return {"family": family, "unit": unit, "scale": scale, "explicit": family != "none" or bool(unit), "denominator": extract_denominator(text), "basis": extract_basis(text)}


def is_aggregate_header(header: str) -> bool:
    return bool(re.search(r"\b(total|combined|all items|overall|sum)\b", str(header or ""), re.I))


def metric_key(header: str) -> str:
    text = re.sub(r"\([^)]*\)", " ", str(header or "").lower())
    text = ISO_DATE_RE.sub(" ", text)
    text = QUARTER_RE.sub(" ", text)
    text = MONTH_RE.sub(" ", text)
    text = WEEK_RE.sub(" ", text)
    out = []
    for tok in tokens(text):
        if tok in STOP_HEADER_TOKENS or tok.isdigit():
            continue
        out.append(tok)
    return " ".join(out)


def jaccard(a: Iterable[str], b: Iterable[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def normalize_table(table: Mapping[str, Any]) -> Dict[str, Any]:
    """Return a rectangular column-oriented table with generated row labels if absent."""
    if "columns" in table:
        cols = []
        raw_cols = table.get("columns") or []
        for i, col in enumerate(raw_cols):
            if isinstance(col, Mapping):
                header = str(col.get("header", col.get("key", f"col{i}")))
                values = list(col.get("values", col.get("cells", [])))
            else:
                header, values = f"col{i}", list(col or [])
            cols.append({"header": header, "values": values})
    elif "rows" in table:
        rows_in = table.get("rows") or []
        headers = list(table.get("header") or table.get("headers") or [])
        width = max((len(r.get("cells", [])) if isinstance(r, Mapping) else len(r) if isinstance(r, list) else 0 for r in rows_in), default=0)
        if not headers:
            headers = [f"col{i}" for i in range(width)]
        cols = [{"header": str(headers[i] if i < len(headers) else f"col{i}"), "values": []} for i in range(width)]
        for row in rows_in:
            cells = row.get("cells", []) if isinstance(row, Mapping) else list(row)
            for i in range(width):
                cols[i]["values"].append(cells[i] if i < len(cells) else "")
    else:
        raise ValueError("table must contain columns or rows")
    n_rows = max((len(c["values"]) for c in cols), default=0)
    for col in cols:
        col["values"] = list(col["values"]) + [""] * (n_rows - len(col["values"]))
    rows = []
    labels_in = table.get("rows") or []
    for r in range(n_rows):
        label = ""
        if r < len(labels_in) and isinstance(labels_in[r], Mapping):
            label = str(labels_in[r].get("label", ""))
        if not label and cols:
            label = str(cols[0]["values"][r]) if not parse_number(cols[0]["values"][r]) else f"row{r+1}"
        rows.append({"label": label, "index": r})
    return {
        "id": str(table.get("id", "")),
        "title": str(table.get("title", "")),
        "source_url": str(table.get("source_url", table.get("source", ""))),
        "columns": cols,
        "rows": rows,
        "n_rows": n_rows,
        "n_cols": len(cols),
    }


def title_time_context(title: str) -> Dict[str, Any]:
    """Conservative date context from a table title, avoiding frequency words."""
    text = str(title or "")
    explicit_years = re.findall(r"\b(?:19|20)\d{2}\b", re.sub(r"\b(?:19|20)\d{2}\s*=\s*100\b", " ", text))
    if len(set(explicit_years)) == 1:
        return {"granularity": "year", "value": explicit_years[0], "explicit": True}
    if len(set(explicit_years)) > 1:
        return {"granularity": "multi_year", "value": "/".join(sorted(set(explicit_years))), "explicit": True}
    if QUARTER_RE.search(text):
        return {"granularity": "quarter", "value": QUARTER_RE.search(text).group(0).lower(), "explicit": True}
    if MONTH_RE.search(text) and YEAR_RE.search(text):
        return {"granularity": "month", "value": MONTH_RE.search(text).group(0).lower(), "explicit": True}
    return {"granularity": "none", "value": "", "explicit": False}


def column_stats(table: Mapping[str, Any], col_idx: int) -> Dict[str, Any]:
    col = table["columns"][col_idx]
    vals = col["values"]
    nums = [parse_number(v) for v in vals]
    numeric = [x for x in nums if x is not None]
    texts = [str(v) for v in vals if str(v).strip()]
    return {
        "header": col["header"],
        "values": vals,
        "nums": nums,
        "numeric": numeric,
        "numeric_frac": len(numeric) / max(1, len(vals)),
        "text_len_mean": sum(len(x) for x in texts) / max(1, len(texts)),
        "unique_frac": len(set(map(str, vals))) / max(1, len(vals)),
        "currency_frac": sum(any(sym in str(v) for sym in CURRENCY_SYMBOLS) for v in vals) / max(1, len(vals)),
        "percent_frac": sum("%" in str(v) or "percent" in str(v).lower() for v in vals) / max(1, len(vals)),
        "date_frac": sum(bool(is_date_like(v) and parse_number(v) is None) for v in vals) / max(1, len(vals)),
        "int_frac": sum(float(x).is_integer() for x in numeric) / max(1, len(numeric)),
        "negative_frac": sum(x < 0 for x in numeric) / max(1, len(numeric)),
        "abs_log_mean": sum(math.log1p(abs(x)) for x in numeric) / max(1, len(numeric)),
        "magnitude_range_log": (math.log1p(max(abs(x) for x in numeric)) - math.log1p(min(abs(x) for x in numeric))) if numeric else 0.0,
        "unit": extract_unit(col["header"], vals),
        "time": (lambda tw: tw if tw["explicit"] or col_idx == 0 else title_time_context(str(table.get("title", ""))))(extract_time_window(col["header"])),
        "metric_key": metric_key(col["header"]),
    }


def hash_features(prefix: str, words: Iterable[str], bins: int, out: Dict[str, float]) -> None:
    # Emit the full finite bin schema, including zeros, so training can use a
    # fixed feature layout without first materializing every sparse dict.
    for idx in range(bins):
        out.setdefault(f"{prefix}_hash_{idx}", 0.0)
    for word in words:
        idx = stable_hash(word) % bins
        out[f"{prefix}_hash_{idx}"] += 1.0


def column_features(table: Mapping[str, Any], col_idx: int, stats: Optional[Mapping[str, Any]] = None) -> Dict[str, float]:
    st = dict(stats or column_stats(table, col_idx))
    header = st["header"]
    low = header.lower()
    tok = tokens(header)
    unit = st["unit"]
    time = st["time"]
    f: Dict[str, float] = {
        "bias": 1.0,
        "col_index_norm": col_idx / max(1, table["n_cols"] - 1),
        "is_first_col": float(col_idx == 0),
        "n_rows_log": math.log1p(table["n_rows"]),
        "n_cols_log": math.log1p(table["n_cols"]),
        "header_len_log": math.log1p(len(header)),
        "header_token_count": len(tok),
        "numeric_frac": st["numeric_frac"],
        "text_len_mean_log": math.log1p(st["text_len_mean"]),
        "unique_frac": st["unique_frac"],
        "currency_frac": st["currency_frac"],
        "percent_frac": st["percent_frac"],
        "date_frac": st["date_frac"],
        "int_frac": st["int_frac"],
        "negative_frac": st["negative_frac"],
        "abs_log_mean": st["abs_log_mean"],
        "magnitude_range_log": st["magnitude_range_log"],
        "unit_explicit": float(unit["explicit"]),
        "unit_scale_log": math.log10(max(1.0, float(unit["scale"]))),
        "time_explicit": float(time["explicit"]),
        "time_year": float(time["granularity"] == "year"),
        "time_quarter": float(time["granularity"] == "quarter"),
        "time_month": float(time["granularity"] == "month"),
        "time_week": float(time["granularity"] == "week"),
        "time_multi_year": float(time["granularity"] == "multi_year"),
        "head_currency": float(any(w in low for w in UNIT_WORDS["currency"])),
        "head_percent": float(any(w in low for w in UNIT_WORDS["percent"])),
        "head_energy": float(any(unit_token_present(w, low) for w in UNIT_WORDS["energy"])),
        "head_mass": float(any(unit_token_present(w, low) for w in UNIT_WORDS["mass"])),
        "head_distance": float(any(unit_token_present(w, low) for w in UNIT_WORDS["distance"])),
        "head_duration": float(any(re.search(r"\b" + re.escape(w) + r"s?\b", low) for w in UNIT_WORDS["duration"])),
        "head_rate": float(bool(re.search(r"\b(rate|ratio|per\s+\w+|/\s*\w+)\b", low))),
        "head_count": float(bool(re.search(r"\b(count|number|people|users|customers|cases|population|employees|units|sales|unemployed|passengers|ridership|medals|beds|production|deliveries)\b", low))),
        "head_index": float("index" in low),
        "head_total": float(bool(re.search(r"\b(total|net|gross)\b", low))),
        "head_average": float(bool(re.search(r"\b(avg|average|mean)\b", low))),
        "head_growth": float(bool(re.search(r"\b(growth|change|increase|decrease|yoy|mom)\b", low))),
    }
    hash_features("colhead", tok, 24, f)
    return f


def row_features(table: Mapping[str, Any], row_idx: int) -> Dict[str, float]:
    label = str(table["rows"][row_idx]["label"])
    low = label.lower()
    tok = tokens(label)
    vals = [table["columns"][c]["values"][row_idx] for c in range(table["n_cols"])]
    nums = [parse_number(v) for v in vals]
    numeric_count = sum(x is not None for x in nums)
    f: Dict[str, float] = {
        "bias": 1.0,
        "row_index_norm": row_idx / max(1, table["n_rows"] - 1),
        "is_last_row": float(row_idx == table["n_rows"] - 1),
        "is_first_row": float(row_idx == 0),
        "n_rows_log": math.log1p(table["n_rows"]),
        "label_len_log": math.log1p(len(label)),
        "label_token_count": len(tok),
        "label_blank": float(not label.strip()),
        "numeric_count": numeric_count,
        "numeric_frac": numeric_count / max(1, len(vals)),
        "contains_total": float(bool(re.search(r"\b(total|overall|combined|all)\b", low))),
        "contains_subtotal": float(bool(re.search(r"\b(subtotal|sub-total|subtotal|sub total)\b", low))),
        "contains_average": float(bool(re.search(r"\b(avg|average|mean)\b", low))),
        "contains_note": float(bool(re.search(r"\b(note|source|footnote|excluding|including)\b", low))),
        "contains_net": float(bool(re.search(r"\bnet\b", low))),
        "label_is_year": float(bool(YEAR_RE.fullmatch(label.strip()))),
    }
    hash_features("rowlabel", tok, 16, f)
    return f


def sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def softmax(scores: Sequence[float]) -> List[float]:
    m = max(scores)
    exps = [math.exp(x - m) for x in scores]
    total = sum(exps)
    return [x / total for x in exps]


class TinyTableModel:
    """Stdlib-only loader/scorer for the exported multi-task linear artifact."""

    def __init__(self, artifact: Mapping[str, Any]):
        self.artifact = artifact
        self.version = artifact.get("format_version", 1)

    @classmethod
    def load(cls, path: str | Path) -> "TinyTableModel":
        return cls(json.loads(Path(path).read_text()))

    @staticmethod
    def _dense(features: Mapping[str, float], spec: Mapping[str, Any]) -> List[float]:
        names = spec["features"]
        means = spec.get("means", [0.0] * len(names))
        scales = spec.get("scales", [1.0] * len(names))
        return [((features.get(name, 0.0) - means[i]) / (scales[i] or 1.0)) for i, name in enumerate(names)]

    def predict_multiclass(self, task: str, features: Mapping[str, float]) -> Dict[str, Any]:
        spec = self.artifact["tasks"][task]
        x = self._dense(features, spec)
        scores = []
        for weights, intercept in zip(spec["coefficients"], spec["intercepts"]):
            scores.append(sum(w * v for w, v in zip(weights, x)) + intercept)
        probs = softmax(scores)
        best = max(range(len(probs)), key=probs.__getitem__)
        return {
            "label": spec["labels"][best],
            "confidence": probs[best],
            "probabilities": dict(zip(spec["labels"], probs)),
        }

    def predict_binary(self, task: str, features: Mapping[str, float]) -> Dict[str, Any]:
        spec = self.artifact["tasks"][task]
        x = self._dense(features, spec)
        score = sum(w * v for w, v in zip(spec["coefficients"], x)) + spec["intercept"]
        prob = sigmoid(score)
        return {"label": bool(prob >= spec.get("threshold", 0.5)), "confidence": prob, "score": score}

    def column_predictions(self, table: Mapping[str, Any]) -> List[Dict[str, Any]]:
        out = []
        for c in range(table["n_cols"]):
            st = column_stats(table, c)
            pred = self.predict_multiclass("column_measure", column_features(table, c, st))
            family_measure = {"currency": "currency", "percent": "percent", "energy": "energy", "mass": "mass", "distance": "distance", "duration": "duration", "index": "index", "temperature": "temperature"}.get(st["unit"]["family"])
            if family_measure and st["unit"]["explicit"]:
                pred["label"] = family_measure
                pred["deterministic_unit_override"] = True
            pred.update({"index": c, "header": st["header"], "unit": st["unit"], "time": st["time"], "metric_key": st["metric_key"], "stats": st})
            out.append(pred)
        return out

    def row_predictions(self, table: Mapping[str, Any], row_indices: Optional[Iterable[int]] = None) -> List[Dict[str, Any]]:
        wanted = set(row_indices) if row_indices is not None else None
        out = []
        for r in range(table["n_rows"]):
            if wanted is not None and r not in wanted:
                pred = {"label": "data", "confidence": 0.0, "probabilities": {}, "scoped_out": True}
            else:
                pred = self.predict_multiclass("row_role", row_features(table, r))
            pred.update({"index": r, "row_label": table["rows"][r]["label"]})
            out.append(pred)
        return out


def pair_features(
    table: Mapping[str, Any],
    kind: str,
    a: int,
    b: int,
    fixed: int,
    col_preds: Sequence[Mapping[str, Any]],
    row_preds: Sequence[Mapping[str, Any]],
) -> Dict[str, float]:
    """Features for comparing two numeric cells in one series.

    kind='column_rows' compares rows a,b inside column fixed.
    kind='row_columns' compares columns a,b inside row fixed.
    """
    if kind == "column_rows":
        col_i = fixed
        row_a, row_b, col_a, col_b = a, b, col_i, col_i
    else:
        row_a = row_b = fixed
        col_a, col_b = a, b
        col_i = col_a
    ca, cb = col_preds[col_a], col_preds[col_b]
    ra, rb = row_preds[row_a], row_preds[row_b]
    va = parse_number(table["columns"][col_a]["values"][row_a])
    vb = parse_number(table["columns"][col_b]["values"][row_b])
    ua, ub = ca["unit"], cb["unit"]
    ta, tb = ca["time"], cb["time"]
    ma, mb = ca["label"], cb["label"]
    metric_a, metric_b = ca.get("metric_key", ""), cb.get("metric_key", "")
    tok_metric_a, tok_metric_b = tokens(metric_a), tokens(metric_b)
    same_metric_exact = float(metric_a == metric_b and bool(metric_a))
    metric_jac = jaccard(tok_metric_a, tok_metric_b)
    same_unit_family = float(ua["family"] == ub["family"] and ua["family"] != "none")
    same_unit_exact = float(bool(ua["unit"]) and ua["unit"] == ub["unit"])
    same_denominator = float((ua.get("denominator") or "") == (ub.get("denominator") or ""))
    same_basis = float((ua.get("basis") or "") == (ub.get("basis") or ""))
    either_denominator = float(bool(ua.get("denominator") or ub.get("denominator")))
    either_basis = float(bool(ua.get("basis") or ub.get("basis")))
    same_time_gran = float(ta["granularity"] == tb["granularity"])
    same_time_value = float(bool(ta["value"]) and ta["value"] == tb["value"])
    both_timeless = float(ta["granularity"] == tb["granularity"] == "none")
    same_measure = float(ma == mb)
    same_role = float(ra["label"] == rb["label"])
    either_total = float(ra["label"] in {"total", "subtotal"} or rb["label"] in {"total", "subtotal"})
    both_data = float(ra["label"] == rb["label"] == "data")
    numeric = float(va is not None and vb is not None)
    ratio_log = 0.0
    magnitude_diff = 0.0
    if numeric and va not in (None, 0) and vb not in (None, 0):
        ratio_log = abs(math.log((abs(vb) + 1e-9) / (abs(va) + 1e-9)))
        magnitude_diff = abs(math.log1p(abs(va)) - math.log1p(abs(vb)))
    label_jac = jaccard(tokens(str(ra.get("row_label", ""))), tokens(str(rb.get("row_label", ""))))
    header_jac = jaccard(tokens(str(ca.get("header", ""))), tokens(str(cb.get("header", ""))))
    agg_a = float(is_aggregate_header(str(ca.get("header", ""))))
    agg_b = float(is_aggregate_header(str(cb.get("header", ""))))
    header_pair_hashes: Dict[str, float] = {}
    toks_a = tokens(str(ca.get("header", "")))
    toks_b = tokens(str(cb.get("header", "")))
    hash_features("pairhead_a", toks_a, 12, header_pair_hashes)
    hash_features("pairhead_b", toks_b, 12, header_pair_hashes)
    for idx in range(32):
        header_pair_hashes.setdefault("paircross_hash_%d" % idx, 0.0)
    for ta in set(toks_a):
        for tb in set(toks_b):
            if ta != tb:
                pair = "|".join(sorted((ta, tb)))
                header_pair_hashes["paircross_hash_%d" % (stable_hash(pair) % 32)] = 1.0
    f = {
        "bias": 1.0,
        "kind_row_pair": float(kind == "column_rows"),
        "kind_column_pair": float(kind == "row_columns"),
        "numeric": numeric,
        "same_measure": same_measure,
        "same_unit_family": same_unit_family,
        "same_unit_exact": same_unit_exact,
        "unit_scale_ratio_log": abs(math.log10((ua.get("scale") or 1.0) / (ub.get("scale") or 1.0))) if ua.get("scale") and ub.get("scale") else 0.0,
        "unit_scale_convertible": same_unit_family * float(ua["family"] in {"currency", "count", "energy", "mass", "distance"}),
        "same_denominator": same_denominator,
        "same_basis": same_basis,
        "either_denominator": either_denominator,
        "either_basis": either_basis,
        "denominator_mismatch": (1.0 - same_denominator) * either_denominator,
        "basis_mismatch": (1.0 - same_basis) * either_basis,
        "same_unit_x_basis": same_unit_family * same_basis,
        "unit_explicit_pair": float(ua["explicit"] and ub["explicit"]),
        "same_time_granularity": same_time_gran,
        "same_time_value": same_time_value,
        "both_timeless": both_timeless,
        "same_metric_exact": same_metric_exact,
        "metric_jaccard": metric_jac,
        "same_role": same_role,
        "both_data": both_data,
        "either_total_or_subtotal": either_total,
        "either_average": float(ra["label"] == "average" or rb["label"] == "average"),
        "measure_currency": float(ma == "currency" and mb == "currency"),
        "measure_percent": float(ma == "percent" and mb == "percent"),
        "measure_count": float(ma == "count" and mb == "count"),
        "measure_rate": float(ma == "rate" and mb == "rate"),
        "measure_generic": float(ma == "generic_number" or mb == "generic_number"),
        "value_ratio_log": min(10.0, ratio_log),
        "magnitude_diff_log": min(10.0, magnitude_diff),
        "both_nonnegative": float(numeric and va >= 0 and vb >= 0),
        "row_label_jaccard": label_jac,
        "header_jaccard": header_jac,
        "position_distance_norm": abs(a - b) / max(1, (table["n_rows"] if kind == "column_rows" else table["n_cols"]) - 1),
        "column_a_aggregate": agg_a,
        "column_b_aggregate": agg_b,
        "either_column_aggregate": float(bool(agg_a or agg_b)),
        "both_columns_aggregate": float(bool(agg_a and agg_b)),
        "column_pair_aggregate_mismatch": float(kind == "row_columns" and bool(agg_a != agg_b)),
        "column_pair_partial_aggregate": float(kind == "row_columns" and bool((agg_a or agg_b) and not (agg_a and agg_b))),
        "same_unit_x_time": same_unit_family * (same_time_value if kind == "column_rows" else same_time_gran),
        "same_measure_x_unit": same_measure * same_unit_family,
        "same_measure_x_time": same_measure * same_time_gran,
        "same_unit_x_time_x_data": same_unit_family * same_time_gran * both_data,
        "metric_exact_x_unit_x_time": same_metric_exact * same_unit_family * same_time_gran,
        "same_role_x_unit": same_role * same_unit_family,
        "total_mismatch_x_unit": (1.0 - same_role) * either_total,
    }
    f.update(header_pair_hashes)
    return f


def canonicalize_table(
    raw_table: Mapping[str, Any],
    model: TinyTableModel,
    threshold: Optional[float] = None,
    needed_pairs: Optional[Iterable[Tuple[str, int, Tuple[int, int]]]] = None,
) -> Dict[str, Any]:
    """Canonicalize a table, optionally scoring only requested pair keys.

    needed_pairs entries are (kind, fixed_index, (item_a, item_b)); item order
    is ignored.  Production chart checks use this to avoid scoring every pair
    in a large source table when only a handful of displayed cells are needed.
    Rows outside those needed pairs are marked `unscored` in the returned row
    metadata instead of spending inference time on them.
    """
    table = normalize_table(raw_table)
    cols = model.column_predictions(table)
    pair_threshold = threshold if threshold is not None else model.artifact["tasks"]["pair_fair"].get("threshold", 0.5)
    needed = None
    needed_rows = None
    if needed_pairs is not None:
        needed = {(kind, fixed, tuple(sorted(items))) for kind, fixed, items in needed_pairs}
        needed_rows = set()
        for kind, fixed, items in needed:
            if kind == "column_rows":
                needed_rows.update(items)
            elif kind == "row_columns":
                needed_rows.add(fixed)
    rows = model.row_predictions(table, row_indices=needed_rows)
    pairs = []
    warnings = set()
    for c in range(table["n_cols"]):
        cp = cols[c]
        if cp["label"] in {"text", "date"} or cp["stats"]["numeric_frac"] < 0.5:
            continue
        for a in range(table["n_rows"]):
            for b in range(a + 1, table["n_rows"]):
                if needed is not None and ("column_rows", c, (a, b)) not in needed:
                    continue
                va = parse_number(table["columns"][c]["values"][a])
                vb = parse_number(table["columns"][c]["values"][b])
                if va is None or vb is None:
                    continue
                feats = pair_features(table, "column_rows", a, b, c, cols, rows)
                pred = model.predict_binary("pair_fair", feats)
                fair = pred["confidence"] >= pair_threshold
                pairs.append({
                    "kind": "column_rows", "column": c, "items": [a, b], "fair": bool(fair),
                    "confidence": pred["confidence"], "values": [va, vb],
                    "labels": [table["rows"][a]["label"], table["rows"][b]["label"]],
                })
                if (not fair) and (rows[a]["label"] in {"total", "subtotal"} or rows[b]["label"] in {"total", "subtotal"}):
                    warnings.add("total or subtotal rows can distort component comparisons")
    for r in range(table["n_rows"]):
        numeric_cols = [c for c in range(table["n_cols"]) if cols[c]["label"] not in {"text", "date"} and parse_number(table["columns"][c]["values"][r]) is not None]
        for pos, a in enumerate(numeric_cols):
            for b in numeric_cols[pos + 1:]:
                if needed is not None and ("row_columns", r, tuple(sorted((a, b)))) not in needed:
                    continue
                feats = pair_features(table, "row_columns", a, b, r, cols, rows)
                pred = model.predict_binary("pair_fair", feats)
                fair = pred["confidence"] >= pair_threshold
                pairs.append({
                    "kind": "row_columns", "row": r, "items": [a, b], "fair": bool(fair),
                    "confidence": pred["confidence"],
                    "values": [parse_number(table["columns"][a]["values"][r]), parse_number(table["columns"][b]["values"][r])],
                    "labels": [table["columns"][a]["header"], table["columns"][b]["header"]],
                })
                if not fair and cols[a]["time"]["granularity"] != cols[b]["time"]["granularity"]:
                    warnings.add("mixed time windows")
                if not fair and cols[a]["unit"]["family"] != cols[b]["unit"]["family"]:
                    warnings.add("mixed units or measures")
    comparable_series = []
    grouped: Dict[Tuple[Any, ...], List[Mapping[str, Any]]] = {}
    for p in pairs:
        if not p["fair"]:
            continue
        key = (p["kind"], p.get("column", p.get("row")))
        grouped.setdefault(key, []).append(p)
    for (kind, fixed), group in grouped.items():
        member_set = set()
        confidence = 0.0
        for p in group:
            member_set.update(p["items"])
            confidence += p["confidence"]
        comparable_series.append({
            "form": "bars" if kind == "column_rows" else "trend",
            "axis": "rows" if kind == "column_rows" else "columns",
            "fixed_index": fixed,
            "members": sorted(member_set),
            "mean_pair_confidence": confidence / len(group),
            "zero_based": True,
        })
    return {
        "columns": [
            {
                "index": c["index"], "header": c["header"], "measure": c["label"], "confidence": c["confidence"],
                "unit": c["unit"], "time": c["time"], "metric_key": c["metric_key"],
            }
            for c in cols
        ],
        "rows": [
            {
                "index": r["index"], "label": r["row_label"],
                "role": "unscored" if r.get("scoped_out") else r["label"],
                "role_confidence": r["confidence"],
            }
            for r in rows
        ],
        "pairs": pairs,
        "comparable_series": comparable_series,
        "warnings": sorted(warnings),
    }


def load_default_model() -> TinyTableModel:
    return TinyTableModel.load(Path(__file__).with_name("artifacts") / "table_semantics_model.json")
