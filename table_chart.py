"""Derive truthful line-chart series from Honeycomb's structured table schema."""

import math
import re
import unicodedata

MAX_CHART_POINTS = 24
MAX_CHART_SERIES = 4

_NUMBER_RE = re.compile(
    r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?%?$"
)
_CURRENCY_PREFIX_RE = re.compile(r"^[\$£€¥]\s*")
_CURRENCY_SUFFIX_RE = re.compile(r"\s*[\$£€¥]$")
_MONTH_NUMBERS = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_COORD_RE = re.compile(
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|"
    r"aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
    r"(?:\s+(\d{2,4}))?$",
    re.IGNORECASE,
)
_QUARTER_COORD_RE = re.compile(r"q([1-4])(?:\s+(\d{2,4}))?$", re.IGNORECASE)
_YEAR_MONTH_COORD_RE = re.compile(r"(\d{4})[-/](0?[1-9]|1[0-2])$")


def _thaw(value):
    if isinstance(value, tuple):
        if value and all(
            isinstance(item, tuple) and len(item) == 2 and isinstance(item[0], str)
            for item in value
        ):
            keys = {item[0] for item in value}
            if {"header", "rows"} <= keys:
                return {key: _thaw(item) for key, item in value}
        return [_thaw(item) for item in value]
    if isinstance(value, list):
        return [_thaw(item) for item in value]
    if isinstance(value, dict):
        return {key: _thaw(item) for key, item in value.items()}
    return value


def parse_number(value):
    """Parse a simple numeric table cell, allowing commas, currency signs and a percent sign."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    text = str(value).strip()
    if not text:
        return None
    text = _CURRENCY_PREFIX_RE.sub("", text)
    text = _CURRENCY_SUFFIX_RE.sub("", text)
    if "," in text:
        unsigned = text[1:] if text[:1] in "+-" else text
        suffix = "%" if unsigned.endswith("%") else ""
        core = unsigned[:-1] if suffix else unsigned
        if re.fullmatch(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?", core) or re.fullmatch(
            r"\d{1,2}(?:,\d{2})*,\d{3}(?:\.\d+)?", core
        ):
            text = text.replace(",", "")
        elif re.fullmatch(r"\d+,\d+", core):
            text = text.replace(",", ".", 1)
        else:
            return None
    if not _NUMBER_RE.match(text):
        return None
    try:
        number = float(text.rstrip("%"))
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def _clean_cell(value):
    return " ".join(str(value or "").split())


def _normalized_table(table):
    table = _thaw(table)
    if not isinstance(table, dict):
        return None
    header = table.get("header")
    rows = table.get("rows")
    if not isinstance(header, list) or not isinstance(rows, list) or not header or not rows:
        return None
    width = len(header)
    if width < 2 or not rows:
        return None
    clean_rows = []
    for row in rows:
        if not isinstance(row, list) or len(row) != width:
            return None
        clean_rows.append([_clean_cell(cell) for cell in row])
    return {
        "title": _clean_cell(table.get("title")),
        "header": [_clean_cell(cell) for cell in header],
        "rows": clean_rows,
    }


def _month_key(text):
    folded = text.casefold()
    decomposed = unicodedata.normalize("NFKD", folded)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _time_token(value):
    text = _clean_cell(value)
    month_match = _MONTH_COORD_RE.fullmatch(text)
    if month_match:
        month = _MONTH_NUMBERS.get(_month_key(month_match.group(1)))
        if month is None:
            return None
        year_text = month_match.group(2)
        return {
            "unit": "month",
            "position": month,
            "year": int(year_text) if year_text else None,
        }
    quarter_match = _QUARTER_COORD_RE.fullmatch(text)
    if quarter_match:
        year_text = quarter_match.group(2)
        return {
            "unit": "quarter",
            "position": int(quarter_match.group(1)),
            "year": int(year_text) if year_text else None,
        }
    year_month_match = _YEAR_MONTH_COORD_RE.fullmatch(text)
    if year_month_match:
        return {
            "unit": "month",
            "position": int(year_month_match.group(2)),
            "year": int(year_month_match.group(1)),
        }
    return None


def _first_after(position, previous, cycle):
    turns = math.ceil((previous + 1 - position) / cycle)
    return turns * cycle + position


def _last_before(position, following, cycle):
    turns = math.floor((following - 1 - position) / cycle)
    return turns * cycle + position


def _bracketed_coordinate(position, left, right, fraction, cycle):
    target = left + (right - left) * fraction
    low = min(left, right)
    high = max(left, right)
    base_turns = math.floor((target - position) / cycle)
    candidates = []
    for turns in range(base_turns - 2, base_turns + 3):
        coordinate = turns * cycle + position
        candidates.append((
            0 if low <= coordinate <= high else 1,
            abs(coordinate - left) + abs(coordinate - right),
            abs(coordinate - target),
            coordinate,
        ))
    return min(candidates)[3]


def _time_coordinates(values):
    parts = [_time_token(value) for value in values]
    if any(part is None for part in parts):
        return None
    units = {part["unit"] for part in parts}
    if len(units) != 1:
        return None
    unit = parts[0]["unit"]
    cycle = 12 if unit == "month" else 4

    def absolute(part):
        year = part["year"]
        if year is not None and year < 100:
            year += 2000 if year <= 49 else 1900
        return year * cycle + part["position"] if year is not None else None

    explicit_indexes = [index for index, part in enumerate(parts) if part["year"] is not None]
    if not explicit_indexes:
        coordinates = [parts[0]["position"]]
        for part in parts[1:]:
            coordinates.append(_first_after(part["position"], coordinates[-1], cycle))
        return coordinates

    first = explicit_indexes[0]
    last = explicit_indexes[-1]
    coordinates = [None] * len(parts)
    for index in explicit_indexes:
        coordinates[index] = absolute(parts[index])
    for index in range(first - 1, -1, -1):
        coordinates[index] = _last_before(
            parts[index]["position"], coordinates[index + 1], cycle
        )
    for left, right in zip(explicit_indexes, explicit_indexes[1:]):
        span = right - left
        for index in range(left + 1, right):
            fraction = (index - left) / span
            coordinates[index] = _bracketed_coordinate(
                parts[index]["position"], coordinates[left], coordinates[right], fraction, cycle
            )
    for index in range(last + 1, len(parts)):
        coordinates[index] = _first_after(
            parts[index]["position"], coordinates[index - 1], cycle
        )
    return coordinates


def _sort_chart_xy(x_raw, x_values, series):
    if not isinstance(x_values, list) or len(x_values) != len(x_raw):
        return x_raw, x_values, series
    order = sorted(range(len(x_values)), key=lambda index: (x_values[index], index))
    if order == list(range(len(x_values))):
        return x_raw, x_values, series
    sorted_series = []
    for item in series:
        sorted_item = dict(item)
        sorted_item["values"] = [item["values"][index] for index in order]
        sorted_item["raw"] = [item["raw"][index] for index in order]
        sorted_series.append(sorted_item)
    return (
        [x_raw[index] for index in order],
        [x_values[index] for index in order],
        sorted_series,
    )


def _time_label(value):
    return _time_token(value) is not None


def _complete_numeric_indexes(values):
    out = []
    for index, value in enumerate(values):
        number = parse_number(value)
        if number is not None:
            out.append((index, number))
    return out


def chart_data(table):
    """Return plottable actual table data, or None when the table cannot be charted faithfully.

    Supports the two common rectangular orientations:
    - row-major: a row-label column plus one or more numeric series columns;
    - column-major: series rows beneath numeric/time-like column headers.
    Wide or sparse tables return None rather than dropping columns or inventing values.
    """
    norm = _normalized_table(table)
    if norm is None:
        return None
    header = norm["header"]
    rows = norm["rows"]
    width = len(header)

    x_header_values = header[1:]
    x_header_numeric = _complete_numeric_indexes(x_header_values)
    first_cell_nonnumeric = sum(
        1 for row in rows if row[0] and parse_number(row[0]) is None
    )
    headers_numeric = len(x_header_numeric) == len(x_header_values)
    x_header_time = _time_coordinates(x_header_values)
    headers_time_like = all(_time_label(value) for value in x_header_values)
    column_major = (
        len(x_header_values) >= 2
        and (headers_numeric or headers_time_like)
        and first_cell_nonnumeric >= max(1, math.ceil(len(rows) * 0.6))
    )

    if column_major:
        point_count = width - 1
        if point_count < 2 or point_count > MAX_CHART_POINTS or len(rows) > MAX_CHART_SERIES:
            return None
        series = []
        for row in rows:
            name = row[0]
            values = [parse_number(cell) for cell in row[1:]]
            if not name or any(value is None for value in values):
                return None
            series.append({
                "name": name,
                "values": values,
                "raw": row[1:],
            })
        if headers_numeric:
            x_values = [number for _, number in x_header_numeric]
        else:
            x_values = x_header_time
        x_raw, x_values, series = _sort_chart_xy(x_header_values, x_values, series)
        return {
            "title": norm["title"],
            "x_label": header[0] or "Category",
            "x_raw": x_raw,
            "x_values": x_values,
            "series": series,
            "orientation": "column-major",
        }

    point_count = len(rows)
    if point_count < 2 or point_count > MAX_CHART_POINTS:
        return None
    series = []
    for col in range(1, width):
        values = [parse_number(row[col]) for row in rows]
        if any(value is None for value in values):
            continue
        series.append({
            "name": header[col] or f"Series {col}",
            "values": values,
            "raw": [row[col] for row in rows],
        })
    if not series or len(series) > MAX_CHART_SERIES:
        return None
    if len(series) != width - 1:
        return None

    x_raw = [row[0] or f"Row {index + 1}" for index, row in enumerate(rows)]
    x_numeric = [parse_number(value) for value in x_raw]
    if all(value is not None for value in x_numeric):
        x_values = x_numeric
    else:
        x_values = _time_coordinates(x_raw)
    x_raw, x_values, series = _sort_chart_xy(x_raw, x_values, series)
    return {
        "title": norm["title"],
        "x_label": header[0] or "Category",
        "x_raw": x_raw,
        "x_values": x_values,
        "series": series,
        "orientation": "row-major",
    }


def chartable(table):
    return chart_data(table) is not None


def kind_for_table(kind, table):
    """Choose an honest diagram kind for a structured table.

    Plottable tables always use CURVE so their values are drawn from the table itself.
    Unplottable tables never use CURVE's generic mathematical plot; their lesson may
    still use a non-chart diagram kind.
    """
    safe = str(kind or "FLOW").upper()
    if not isinstance(_thaw(table), dict):
        return safe
    if chart_data(table) is not None:
        return "CURVE"
    return "FLOW" if safe == "CURVE" else safe


def planning_excerpt(excerpt, force=False):
    """Append the table-planning contract when serialized table markup is present."""
    text = str(excerpt or "")
    if not force and ("\n|" not in text or "| ---" not in text):
        return excerpt
    return (
        text.rstrip()
        + "\n\nDiagram planning requirement: treat the table rows and columns as data. "
        + "If a category/time column has numeric series columns, or numeric/time column headers have series rows, choose CURVE "
        + "and provide 3-4 items about the real series, values, or trend. If the table is not numeric "
        + "enough to plot faithfully, do not choose CURVE; choose a non-chart kind and satisfy that "
        + "kind's item count exactly."
    )


def plan_topic_with_table(nexus, term, excerpt, table):
    """Plan a table lesson, retrying an unplottable table as a non-chart diagram.

    Models often choose COMPARE for feature matrices while emitting one item per row,
    which fails COMPARE's exact two-item contract. FLOW preserves those truthful items
    without invoking CURVE's generic plot.
    """
    try:
        if isinstance(table, dict) and chart_data(table) is not None:
            return nexus.plan_topic(term, excerpt, enforce_kind="CURVE")
        return nexus.plan_topic(term, excerpt)
    except ValueError as exc:
        if isinstance(table, dict) and chart_data(table) is None and "Expected" in str(exc):
            return nexus.plan_topic(term, excerpt, enforce_kind="FLOW")
        raise


def endpoint_summary(data, limit=52):
    """Compact truthful readout using the first and last raw values of each series."""
    if not isinstance(data, dict):
        return ""
    parts = []
    for series in data.get("series") or []:
        raw = series.get("raw") or []
        if len(raw) >= 2:
            parts.append(f"{series.get('name') or 'Series'} {raw[0]}→{raw[-1]}")
    text = " · ".join(parts)
    if len(text) > limit:
        text = text[:max(0, limit - 1)].rstrip() + "…"
    return text
