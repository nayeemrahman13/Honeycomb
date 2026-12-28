"""Runtime bridge from compact chart requests to the table-semantics model."""

from __future__ import annotations

import math
import os
import re
from itertools import product
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .core import SCALE_WORDS, UNIT_WORDS, TinyTableModel, canonicalize_table, extract_unit, parse_number, tokens

_MODEL = None
_MODEL_PATH = None


def _norm(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip().lower())


def _model():
    global _MODEL, _MODEL_PATH
    if os.environ.get("HONEYCOMB_DISABLE_TABLE_SEMANTICS"):
        return None
    path = Path(os.environ.get("HONEYCOMB_TABLE_SEMANTICS_MODEL") or (Path(__file__).with_name("artifacts") / "table_semantics_model.json"))
    if _MODEL is not None and _MODEL_PATH == path:
        return _MODEL
    try:
        _MODEL = TinyTableModel.load(path)
        _MODEL_PATH = path
    except Exception:
        _MODEL = None
        _MODEL_PATH = path
    return _MODEL


def valid_table_shape(table: Any) -> bool:
    """Return whether ``table`` uses the shared rectangular table object schema."""
    if not isinstance(table, dict):
        return False
    header = table.get("header")
    rows = table.get("rows")
    title = table.get("title", "")
    if not isinstance(title, str) or not isinstance(header, list) or not isinstance(rows, list):
        return False
    if not 2 <= len(header) <= 24 or not 1 <= len(rows) <= 200:
        return False
    if not all(isinstance(cell, str) for cell in header):
        return False
    return all(
        isinstance(row, list)
        and len(row) == len(header)
        and all(isinstance(cell, str) for cell in row)
        for row in rows
    )


def _split_pipe_line(line: str) -> List[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|"):
        text = text[:-1]
    return [cell.strip() for cell in text.split("|")]


def _separator_row(cells: Sequence[str]) -> bool:
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell.strip()) for cell in cells)


def extract_text_tables(text: str) -> List[Dict[str, Any]]:
    """Extract simple public-table shapes from markdown or tab-delimited text.

    This deliberately handles only unambiguous rectangular text. It is not a
    general HTML/PDF table extractor; those extractors belong upstream.
    """
    tables: List[Dict[str, Any]] = []
    lines = str(text or "").splitlines()

    i = 0
    while i + 2 < len(lines):
        if "|" not in lines[i] or "|" not in lines[i + 1]:
            i += 1
            continue
        header = _split_pipe_line(lines[i])
        sep = _split_pipe_line(lines[i + 1])
        if len(header) < 2 or len(sep) != len(header) or not _separator_row(sep):
            i += 1
            continue
        rows = []
        j = i + 2
        while j < len(lines) and "|" in lines[j]:
            cells = _split_pipe_line(lines[j])
            if len(cells) != len(header) or _separator_row(cells):
                break
            rows.append(cells)
            j += 1
        if len(rows) >= 2:
            title = ""
            k = i - 1
            while k >= 0 and not lines[k].strip():
                k -= 1
            if k >= 0 and "|" not in lines[k]:
                title = lines[k].strip()
            tables.append({"title": title, "header": header, "rows": rows})
        i = max(j, i + 1)

    blocks: List[List[str]] = []
    current: List[str] = []
    for line in lines + [""]:
        if "\t" in line and line.strip():
            current.append(line.rstrip("\n"))
        else:
            if current:
                blocks.append(current)
                current = []
    for block in blocks:
        rows = [[cell.strip() for cell in line.split("\t")] for line in block]
        width = len(rows[0])
        if width >= 2 and len(rows) >= 3 and all(len(row) == width for row in rows):
            tables.append({"title": "", "header": rows[0], "rows": rows[1:]})
    return tables


def _pair_lookup(canonical: Mapping[str, Any], kind: str, fixed: int) -> Dict[frozenset, Mapping[str, Any]]:
    return {
        frozenset(pair["items"]): pair
        for pair in canonical.get("pairs", [])
        if pair.get("kind") == kind and pair.get("column" if kind == "column_rows" else "row") == fixed
    }


_SCALE_TOKENS = set(SCALE_WORDS)
_UNIT_TOKENS = {word for words in UNIT_WORDS.values() for word in words if word.isalpha() or len(word) == 3}
_UNIT_ALIASES = {
    "yd": "yard", "yards": "yard", "yard": "yard",
    "inches": "inch", "inch": "inch",
    "ft": "foot", "feet": "foot", "foot": "foot",
    "s": "second", "sec": "second", "secs": "second", "second": "second", "seconds": "second",
}


def _unit_identity(unit: Any) -> str:
    text = str(unit or "").lower().strip()
    if not text:
        return ""
    for word in sorted(_SCALE_TOKENS, key=len, reverse=True):
        text = re.sub(r"\b" + re.escape(word) + r"\b", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return _UNIT_ALIASES.get(text, text)


def _simple_caption_unit(text: str) -> Dict[str, Any]:
    """Parse only terse unit captions, not whatever prose happened to precede a table."""
    caption = str(text or "").strip()
    if not caption or len(caption) > 80 or caption.endswith(('.', ';', ':')):
        return extract_unit("")
    toks = tokens(caption)
    unit_like = set(_UNIT_TOKENS) | {"usd", "eur", "gbp", "jpy"}
    allowed = unit_like | _SCALE_TOKENS | {"in", "per"}
    if toks and all(tok in allowed for tok in toks) and any(tok in unit_like for tok in toks):
        return extract_unit(caption)
    return extract_unit("")


def _incomplete_rate_unit(unit: Mapping[str, Any]) -> bool:
    return unit.get("family") == "rate" and unit.get("unit") == "rate"


def _merge_caption_unit(col_unit: Mapping[str, Any], caption_unit: Mapping[str, Any]) -> Dict[str, Any]:
    if _unit_unknown(caption_unit):
        return dict(col_unit)
    if _unit_unknown(col_unit):
        return dict(caption_unit)
    if not _incomplete_rate_unit(col_unit):
        return dict(col_unit)
    if not (col_unit.get("denominator") or caption_unit.get("denominator")):
        return dict(col_unit)
    merged = dict(caption_unit)
    if col_unit.get("denominator"):
        merged["denominator"] = col_unit.get("denominator")
    if col_unit.get("basis"):
        merged["basis"] = col_unit.get("basis")
    if (col_unit.get("scale") or 1.0) != 1.0:
        merged["scale"] = col_unit.get("scale")
    return merged


def _unit_unknown(unit: Mapping[str, Any]) -> bool:
    return unit.get("family") in {"", "none"}


def _units_conflict(col_unit: Mapping[str, Any], requested_unit: Mapping[str, Any]) -> bool:
    """True only when two explicit unit readings disagree; unknown is permissive."""
    if _incomplete_rate_unit(col_unit) or _incomplete_rate_unit(requested_unit):
        incomplete = col_unit if _incomplete_rate_unit(col_unit) else requested_unit
        other = requested_unit if incomplete is col_unit else col_unit
        incomplete_den = _unit_identity(incomplete.get("denominator"))
        other_den = _unit_identity(other.get("denominator"))
        if incomplete_den and incomplete_den != other_den:
            return True
        return (col_unit.get("scale") or 1.0) != (requested_unit.get("scale") or 1.0)
    if _unit_unknown(requested_unit) or _unit_unknown(col_unit):
        return False
    if col_unit.get("family") != requested_unit.get("family"):
        return True
    if (col_unit.get("scale") or 1.0) != (requested_unit.get("scale") or 1.0):
        return True
    if _unit_identity(col_unit.get("denominator")) != _unit_identity(requested_unit.get("denominator")):
        return True
    return bool(col_unit.get("unit") and requested_unit.get("unit") and _unit_identity(col_unit.get("unit")) != _unit_identity(requested_unit.get("unit")))


def _same_display_unit(ua: Mapping[str, Any], ub: Mapping[str, Any]) -> bool:
    incomplete_rate = _incomplete_rate_unit(ua) or _incomplete_rate_unit(ub)
    if not incomplete_rate and ua.get("family") != ub.get("family"):
        return False
    if (ua.get("scale") or 1.0) != (ub.get("scale") or 1.0):
        return False
    if _unit_identity(ua.get("denominator")) != _unit_identity(ub.get("denominator")):
        return False
    if (ua.get("basis") or "") != (ub.get("basis") or ""):
        return False
    return not (ua.get("unit") and ub.get("unit") and _unit_identity(ua.get("unit")) != _unit_identity(ub.get("unit")))


def _cross_column_direct_compatible(col_a: Mapping[str, Any], col_b: Mapping[str, Any], row_a: Mapping[str, Any], row_b: Mapping[str, Any]) -> bool:
    ua, ub = col_a.get("unit") or {}, col_b.get("unit") or {}
    ta, tb = col_a.get("time") or {}, col_b.get("time") or {}
    same_time = ta.get("granularity") == tb.get("granularity") and (
        not (ta.get("value") or tb.get("value")) or ta.get("value") == tb.get("value")
    )
    return bool(
        row_a.get("role") == row_b.get("role") == "data"
        and (col_a.get("measure") == col_b.get("measure") or _norm(col_a.get("header")) == _norm(col_b.get("header")))
        and col_a.get("metric_key") and col_a.get("metric_key") == col_b.get("metric_key")
        and _same_display_unit(ua, ub)
        and (not (_unit_unknown(ua) and _unit_unknown(ub)) or _norm(col_a.get("header")) == _norm(col_b.get("header")))
        and same_time
    )


def _fill_duplicate_table_titles(raw_tables: Sequence[Mapping[str, Any]]) -> None:
    """Use a duplicate copy's caption when another copy omitted it.

    A circled table can arrive both as a structured object and as markdown-like
    OCR. Those copies share rows but may differ only because extraction dropped
    the visible caption; the caption-bearing copy must not be bypassed merely
    because the bare copy is assessed first.
    """
    titles_by_shape = {}
    for raw in raw_tables:
        key = (
            tuple(raw.get("header") or []),
            tuple(tuple(row) for row in (raw.get("rows") or [])),
        )
        titles_by_shape.setdefault(key, set()).add(str(raw.get("title") or "").strip())
    for raw in raw_tables:
        if str(raw.get("title") or "").strip():
            continue
        key = (
            tuple(raw.get("header") or []),
            tuple(tuple(row) for row in (raw.get("rows") or [])),
        )
        titles = {title for title in titles_by_shape.get(key, set()) if title}
        if len(titles) == 1:
            raw["title"] = next(iter(titles))


def _match_structured_rows(
    rows: Sequence[Tuple[str, float]],
    unit: str,
    text: str,
    model: TinyTableModel,
    tables: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Optional[Dict[str, Any]]:
    requested_unit = extract_unit(unit or "")
    explicit_unit_mismatches = []
    raw_tables = [dict(table) for table in (tables or []) if valid_table_shape(table)]
    raw_tables.extend(extract_text_tables(text))
    _fill_duplicate_table_titles(raw_tables)
    for raw in raw_tables:
        width = len(raw.get("header") or [])
        if width < 2:
            continue

        # Collect candidates independently for each requested bar.  Counting
        # raw cell hits is not enough: repeated source labels can produce two
        # hits for one bar while another bar is absent.
        candidates: List[List[Tuple[str, float, int, int]]] = []
        complete = True
        for label, value in rows:
            label_key = _norm(label)
            found: List[Tuple[str, float, int, int]] = []
            for r, cells in enumerate(raw.get("rows") or []):
                if _norm(cells[0] if cells else "") != label_key:
                    continue
                for c in range(1, width):
                    parsed = parse_number(cells[c] if c < len(cells) else "")
                    if parsed is not None and math.isclose(parsed, float(value), rel_tol=1e-7, abs_tol=1e-7):
                        found.append((label, value, r, c))
            if not found:
                complete = False
                break
            candidates.append(found)
        # A partial structured match is not evidence that the whole chart is
        # safe.  Fall through to the label-only check so an unmatched explicit
        # Total/Subtotal bar can still be rejected there.
        if not complete or len(candidates) < 2:
            continue

        # Filter explicitly incompatible units before enumeration. Unknown
        # column units stay eligible because many tables declare their unit in
        # a title or caption rather than in every bare column header.
        caption_unit = _simple_caption_unit(raw.get("title") or "")
        raw_units = []
        for c in range(width):
            values = [(cells[c] if c < len(cells) else "") for cells in (raw.get("rows") or [])]
            col_unit = extract_unit((raw.get("header") or [""] * width)[c], values)
            col_unit = _merge_caption_unit(col_unit, caption_unit)
            raw_units.append(col_unit)
        filtered_candidates = []
        all_unit_mismatches = []
        for found in candidates:
            kept = []
            mismatched = []
            for cell in found:
                if _units_conflict(raw_units[cell[3]], requested_unit):
                    mismatched.append(cell)
                else:
                    kept.append(cell)
            if not kept:
                all_unit_mismatches.extend(mismatched)
                break
            filtered_candidates.append(kept)
        if len(filtered_candidates) != len(candidates):
            if all_unit_mismatches:
                first = all_unit_mismatches[0]
                explicit_unit_mismatches.append((
                    "requested unit", (raw.get("header") or [""] * width)[first[3]],
                    [unit, raw_units[first[3]]], 0.0,
                ))
            continue
        candidates = filtered_candidates

        assignment_count = 1
        for found in candidates:
            assignment_count *= len(found)
        if assignment_count > 2048:
            continue
        assignments = []
        for combo in product(*candidates):
            cells = {(r, c) for _, _, r, c in combo}
            if len(cells) == len(combo):
                assignments.append(combo)
        if not assignments:
            continue

        needed_pairs = set()
        for i, found_a in enumerate(candidates):
            for j, found_b in enumerate(candidates[i + 1:], i + 1):
                for a in found_a:
                    for b in found_b:
                        if (a[2], a[3]) == (b[2], b[3]):
                            continue
                        if a[3] == b[3]:
                            needed_pairs.add(("column_rows", a[3], tuple(sorted((a[2], b[2])))))
                        else:
                            cols = tuple(sorted((a[3], b[3])))
                            needed_pairs.add(("row_columns", a[2], cols))
                            needed_pairs.add(("row_columns", b[2], cols))
        if len(needed_pairs) > 256:
            continue
        try:
            canonical = canonicalize_table(raw, model, needed_pairs=needed_pairs)
        except Exception:
            continue
        for c, raw_unit in enumerate(raw_units):
            if c < len(canonical.get("columns", [])):
                canonical["columns"][c]["unit"] = dict(raw_unit)

        def assess_assignment(assignment: Sequence[Tuple[str, float, int, int]]) -> Tuple[List[Any], List[Any]]:
            unfair = []
            low_confidence = []
            columns = canonical.get("columns", [])
            canonical_rows = canonical.get("rows", [])

            def matches_requested_unit(col: Mapping[str, Any]) -> bool:
                return not _units_conflict(col.get("unit") or {}, requested_unit)

            for _, _, _, c in assignment:
                col = columns[c] if c < len(columns) else {}
                if not matches_requested_unit(col):
                    unfair.append(("requested unit", col.get("header"), [unit, col.get("unit")], 0.0))
            if unfair:
                return unfair, low_confidence

            for i, a in enumerate(assignment):
                for b in assignment[i + 1:]:
                    if a[3] == b[3]:
                        lookup = _pair_lookup(canonical, "column_rows", a[3])
                        pair = lookup.get(frozenset((a[2], b[2])))
                        if pair is None:
                            continue
                        if not pair.get("fair"):
                            unfair.append((a[0], b[0], pair.get("labels"), pair.get("confidence")))
                        elif pair.get("confidence", 1.0) < 0.65:
                            low_confidence.append((a[0], b[0], pair.get("confidence")))
                        continue

                    col_a = columns[a[3]] if a[3] < len(columns) else {}
                    col_b = columns[b[3]] if b[3] < len(columns) else {}
                    row_a = canonical_rows[a[2]] if a[2] < len(canonical_rows) else {}
                    row_b = canonical_rows[b[2]] if b[2] < len(canonical_rows) else {}
                    pair_scores = []
                    for row_idx in (a[2], b[2]):
                        lookup = _pair_lookup(canonical, "row_columns", row_idx)
                        pair = lookup.get(frozenset((a[3], b[3])))
                        if pair is not None:
                            pair_scores.append(pair)
                    compatible = _cross_column_direct_compatible(col_a, col_b, row_a, row_b)
                    if not compatible or any(not pair.get("fair") for pair in pair_scores):
                        confidence = min((pair.get("confidence", 0.0) for pair in pair_scores), default=0.0)
                        unfair.append((a[0], b[0], [col_a.get("header"), col_b.get("header")], confidence))
                    elif pair_scores:
                        confidence = min(pair.get("confidence", 1.0) for pair in pair_scores)
                        if confidence < 0.65:
                            low_confidence.append((a[0], b[0], confidence))
            return unfair, low_confidence

        first_unfair = None
        first_low = None
        for assignment in assignments:
            unfair, low_confidence = assess_assignment(assignment)
            if unfair:
                if first_unfair is None:
                    first_unfair = unfair
                continue
            if low_confidence:
                if first_low is None:
                    first_low = low_confidence
                continue
            return {"ok": True, "mode": "structured_table", "unfair": [], "matches": len(rows)}
        if first_low is not None:
            return {"ok": False, "mode": "structured_table", "unfair": first_low, "matches": len(rows)}
        return {"ok": False, "mode": "structured_table", "unfair": first_unfair or [], "matches": len(rows)}
    if explicit_unit_mismatches:
        return {"ok": False, "mode": "structured_table", "unfair": explicit_unit_mismatches[:1], "matches": len(rows)}
    return None


def assess_bar_rows(
    rows: Sequence[Tuple[str, float]],
    unit: str,
    source_text: str = "",
    tables: Optional[Sequence[Mapping[str, Any]]] = None,
) -> Dict[str, Any]:
    """Return whether all requested bar rows are mutually fair comparisons.

    Failure closed would make the model a runtime dependency Honeycomb cannot
    ship without; failure open preserves existing behavior when the artifact
    or an ambiguous source table is absent. When the model does recognize a
    structured table or a total/average row, the comparison is rejected.
    """
    model = _model()
    if model is None:
        return {"ok": True, "mode": "unavailable"}
    structured = _match_structured_rows(rows, unit, source_text, model, tables=tables)
    if structured is not None:
        return structured

    table = {
        "title": "",
        "columns": [
            {"header": "Item", "values": [label for label, _ in rows]},
            {"header": str(unit or "value"), "values": [str(value) for _, value in rows]},
        ],
    }
    try:
        canonical = canonicalize_table(table, model)
    except Exception:
        return {"ok": True, "mode": "error"}
    lookup = _pair_lookup(canonical, "column_rows", 1)
    unfair = []
    uncertain = []
    for a in range(len(rows)):
        for b in range(a + 1, len(rows)):
            pair = lookup.get(frozenset((a, b)))
            if pair is None:
                uncertain.append((rows[a][0], rows[b][0], None))
            elif not pair.get("fair"):
                unfair.append((rows[a][0], rows[b][0], pair.get("labels"), pair.get("confidence")))
    if unfair:
        return {"ok": False, "mode": "single_series", "unfair": unfair}
    return {"ok": True, "mode": "single_series", "uncertain": uncertain}
