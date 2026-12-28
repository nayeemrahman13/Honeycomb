"""Runtime bridge from compact chart requests to the table-semantics model."""

from __future__ import annotations

import math
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .core import TinyTableModel, canonicalize_table, parse_number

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
            tables.append({"title": "", "header": header, "rows": rows})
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


def _match_structured_rows(rows: Sequence[Tuple[str, float]], text: str, model: TinyTableModel) -> Optional[Dict[str, Any]]:
    wanted = {_norm(label): (label, value) for label, value in rows}
    for raw in extract_text_tables(text):
        width = len(raw.get("header") or [])
        if width < 2:
            continue
        matches: List[Tuple[str, float, int, int]] = []
        for r, cells in enumerate(raw.get("rows") or []):
            label_key = _norm(cells[0] if cells else "")
            if label_key not in wanted:
                continue
            label, value = wanted[label_key]
            for c in range(1, width):
                parsed = parse_number(cells[c] if c < len(cells) else "")
                if parsed is not None and math.isclose(parsed, float(value), rel_tol=1e-7, abs_tol=1e-7):
                    matches.append((label, value, r, c))
                    break
        # A partial structured match is not evidence that the whole chart is
        # safe.  Fall through to the label-only check so an unmatched explicit
        # Total/Subtotal bar can still be rejected there.
        if len(matches) < 2 or len(matches) < len(wanted):
            continue

        needed_pairs = set()
        for i, a in enumerate(matches):
            for b in matches[i + 1:]:
                if a[3] == b[3]:
                    needed_pairs.add(("column_rows", a[3], tuple(sorted((a[2], b[2])))))
                else:
                    cols = tuple(sorted((a[3], b[3])))
                    needed_pairs.add(("row_columns", a[2], cols))
                    needed_pairs.add(("row_columns", b[2], cols))
        try:
            canonical = canonicalize_table(raw, model, needed_pairs=needed_pairs)
        except Exception:
            continue

        unfair = []
        low_confidence = []
        # Cells in one numeric column are the ordinary bar-comparison case.
        # Cells in different columns need a stricter direct-bar check: same
        # measure/metric/time context and display scale, plus the model's
        # cross-column pair decision. Convertible-but-unscaled units are not
        # enough because the chart draws the displayed numbers as supplied.
        for i, a in enumerate(matches):
            for b in matches[i + 1:]:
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

                col_a = canonical.get("columns", [])[a[3]] if a[3] < len(canonical.get("columns", [])) else {}
                col_b = canonical.get("columns", [])[b[3]] if b[3] < len(canonical.get("columns", [])) else {}
                row_a = canonical.get("rows", [])[a[2]] if a[2] < len(canonical.get("rows", [])) else {}
                row_b = canonical.get("rows", [])[b[2]] if b[2] < len(canonical.get("rows", [])) else {}
                ua, ub = col_a.get("unit") or {}, col_b.get("unit") or {}
                ta, tb = col_a.get("time") or {}, col_b.get("time") or {}
                same_time = ta.get("granularity") == tb.get("granularity") and (
                    not (ta.get("value") or tb.get("value")) or ta.get("value") == tb.get("value")
                )
                direct_compatible = (
                    row_a.get("role") == row_b.get("role") == "data"
                    and col_a.get("measure") == col_b.get("measure")
                    and col_a.get("metric_key") and col_a.get("metric_key") == col_b.get("metric_key")
                    and ua.get("family") == ub.get("family") and ua.get("family") != "none"
                    and (ua.get("scale") or 1.0) == (ub.get("scale") or 1.0)
                    and (ua.get("denominator") or "") == (ub.get("denominator") or "")
                    and (ua.get("basis") or "") == (ub.get("basis") or "")
                    and same_time
                )
                pair_scores = []
                for row_idx in (a[2], b[2]):
                    lookup = _pair_lookup(canonical, "row_columns", row_idx)
                    pair_scores.append(lookup.get(frozenset((a[3], b[3]))))
                if not direct_compatible or any(pair is None or not pair.get("fair") for pair in pair_scores):
                    confidence = min((pair or {}).get("confidence", 0.0) for pair in pair_scores)
                    unfair.append((a[0], b[0], [col_a.get("header"), col_b.get("header")], confidence))
                else:
                    confidence = min(pair.get("confidence", 1.0) for pair in pair_scores)
                    if confidence < 0.65:
                        low_confidence.append((a[0], b[0], confidence))
        if unfair:
            return {"ok": False, "mode": "structured_table", "unfair": unfair, "matches": len(matches)}
        return {"ok": not low_confidence, "mode": "structured_table", "unfair": low_confidence, "matches": len(matches)}
    return None


def assess_bar_rows(rows: Sequence[Tuple[str, float]], unit: str, source_text: str = "") -> Dict[str, Any]:
    """Return whether all requested bar rows are mutually fair comparisons.

    Failure closed would make the model a runtime dependency Honeycomb cannot
    ship without; failure open preserves existing behavior when the artifact
    or an ambiguous source table is absent. When the model does recognize a
    structured table or a total/average row, the comparison is rejected.
    """
    model = _model()
    if model is None:
        return {"ok": True, "mode": "unavailable"}
    structured = _match_structured_rows(rows, source_text, model)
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
