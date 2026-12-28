"""Optional local table-structure inference for authorized circled crops.

The production path is lazy and optional: when ONNX Runtime, Pillow, numpy or
the bundled model are unavailable, extraction returns None and callers keep the
previous OCR-only behavior. The model detects rows and columns; Honeycomb's
already-authorized OCR boxes supply the text.
"""

import base64
import io
import os
import threading
import time
from pathlib import Path

MODEL_PATH = Path(__file__).with_name("model_quantized.onnx")
MODEL_REPO = "tinylens/table-structure-detector-small"
MODEL_LICENSE = "Apache-2.0"
IMAGE_SIZE = 960
CLASSES = [
    "table",
    "table column",
    "table row",
    "table column header",
    "table projected row header",
    "table spanning cell",
]
_lock = threading.Lock()
_session = None
_session_error = ""


def _enabled():
    return os.environ.get("HONEYCOMB_TABLE_STRUCTURE", "1").strip().lower() not in ("0", "false", "off", "no")


def _threshold():
    try:
        return float(os.environ.get("HONEYCOMB_TABLE_STRUCTURE_THRESHOLD", "0.35"))
    except ValueError:
        return 0.35


def _load_session():
    global _session, _session_error
    if not _enabled():
        _session_error = "disabled"
        return None
    if _session is not None or _session_error:
        return _session
    if not MODEL_PATH.exists():
        _session_error = "model artifact missing"
        return None
    try:
        import onnxruntime as ort
        _session = ort.InferenceSession(str(MODEL_PATH), providers=["CPUExecutionProvider"])
    except Exception as exc:
        _session_error = str(exc)[:200]
        _session = None
    return _session


def status():
    with _lock:
        ok = _load_session() is not None
        return {
            "available": ok,
            "error": "" if ok else _session_error,
            "model": MODEL_REPO,
            "license": MODEL_LICENSE,
            "model_path": str(MODEL_PATH),
            "model_size_bytes": MODEL_PATH.stat().st_size if MODEL_PATH.exists() else 0,
        }


def decode_data_url(data_url):
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return None
    try:
        _header, encoded = data_url.split(",", 1)
        raw = base64.b64decode(encoded, validate=False)
        if not raw or len(raw) > 30 * 1024 * 1024:
            return None
        from PIL import Image
        img = Image.open(io.BytesIO(raw)).convert("RGB")
        img.load()
        return img
    except Exception:
        return None


def _overlap_len(a0, a1, b0, b1):
    return max(0.0, min(a1, b1) - max(a0, b0))


def _nms(dets, threshold=0.55):
    out = []
    for cls in sorted({d["label"] for d in dets}):
        group = sorted((d for d in dets if d["label"] == cls), key=lambda d: -d["score"])
        keep = []
        for det in group:
            x0, y0, x1, y1 = det["box"]
            area = max(0.0, x1 - x0) * max(0.0, y1 - y0)
            duplicate = False
            for prior in keep:
                a0, b0, a1, b1 = prior["box"]
                inter = _overlap_len(x0, x1, a0, a1) * _overlap_len(y0, y1, b0, b1)
                other = max(0.0, a1 - a0) * max(0.0, b1 - b0)
                if area and other and inter / min(area, other) > threshold:
                    duplicate = True
                    break
            if not duplicate:
                keep.append(det)
        out.extend(keep)
    return out


def detect_structure(img):
    """Run the image model. Returns (detections, elapsed_ms) or (None, elapsed)."""
    with _lock:
        session = _load_session()
    if session is None:
        return None, 0.0
    try:
        import numpy as np
        from PIL import Image
        resampling = getattr(Image, "Resampling", Image).BILINEAR
        arr = np.asarray(img.resize((IMAGE_SIZE, IMAGE_SIZE), resampling), dtype=np.float32) / 255.0
        x = arr.transpose(2, 0, 1)[None]
        t0 = time.perf_counter()
        scores, boxes = session.run(None, {"pixel_values": x})
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
    except Exception:
        return None, 0.0

    width, height = img.size
    dets = []
    arr = scores[0]
    try:
        import numpy as np
        queries, classes = np.nonzero(arr > _threshold())
    except Exception:
        return None, elapsed_ms
    for q, c in zip(queries, classes):
        cx, cy, w, h = boxes[0, q]
        box = [
            (cx - w / 2) * width,
            (cy - h / 2) * height,
            (cx + w / 2) * width,
            (cy + h / 2) * height,
        ]
        label = CLASSES[c] if c < len(CLASSES) else str(c)
        dets.append({"label": label, "score": float(arr[q, c]), "box": box})
    return _nms(dets), elapsed_ms


def _band_score(box, band, horizontal):
    a0, a1 = (box[0], box[2]) if horizontal else (box[1], box[3])
    b0, b1 = (band[0], band[2]) if horizontal else (band[1], band[3])
    width = min(max(1.0, a1 - a0), max(1.0, b1 - b0))
    overlap = _overlap_len(a0, a1, b0, b1) / width
    center = (a0 + a1) / 2.0
    if b0 <= center <= b1:
        overlap = max(overlap, 0.55)
    return overlap


def _best_band(box, bands, horizontal, minimum=0.22):
    best = None
    best_score = 0.0
    for idx, band in enumerate(bands):
        score = _band_score(box, band, horizontal)
        if score > best_score:
            best = idx
            best_score = score
    return best if best is not None and best_score >= minimum else None


def _local_box(block, crop_rect, width, height):
    try:
        bx = float(block.get("x"))
        by = float(block.get("y"))
        bw = float(block.get("w"))
        bh = float(block.get("h"))
        cx = float(crop_rect.get("x"))
        cy = float(crop_rect.get("y"))
        cw = float(crop_rect.get("w"))
        ch = float(crop_rect.get("h"))
    except (TypeError, ValueError, AttributeError):
        return None
    if cw <= 0 or ch <= 0 or bw <= 0 or bh <= 0:
        return None
    lx = (bx - cx) / cw
    ly = (by - cy) / ch
    lw = bw / cw
    lh = bh / ch
    x0 = max(0.0, min(width, lx * width))
    y0 = max(0.0, min(height, ly * height))
    x1 = max(0.0, min(width, (lx + lw) * width))
    y1 = max(0.0, min(height, (ly + lh) * height))
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return None
    return [x0, y0, x1, y1]


def _split_text_across_columns(text, box, columns, col_indexes):
    clean = " ".join(str(text or "").split())
    if not clean:
        return {}
    if len(col_indexes) == 1:
        return {col_indexes[0]: clean}
    x0, _y0, x1, _y1 = box
    width = max(1.0, x1 - x0)
    ordered = list(col_indexes)
    assigned = {idx: [] for idx in ordered}

    # Apple Vision commonly returns one observation for a whole visual line.
    # It does not expose glyph boxes, so approximate each token's center as
    # proportional to its character offset, then keep tokens whole in the
    # column containing that center. This is deliberately conservative: when
    # no token geometry is usable, the whole line goes to its strongest column
    # instead of being duplicated across cells.
    tokens = []
    cursor = 0
    for part in clean.split(" "):
        start = cursor
        end = start + len(part)
        tokens.append((part, start, end))
        cursor = end + 1
    total = max(1, len(clean))
    for token, start, end in tokens:
        if not token:
            continue
        center_x = x0 + (((start + end) / 2.0) / total) * width
        best = None
        best_distance = None
        for idx in ordered:
            cbox = columns[idx]["box"]
            center_col = (cbox[0] + cbox[2]) / 2.0
            distance = abs(center_x - center_col)
            if cbox[0] <= center_x <= cbox[2]:
                distance = 0.0
            if best is None or distance < best_distance:
                best = idx
                best_distance = distance
        if best is not None:
            assigned[best].append(token)

    out = {idx: " ".join(parts).strip() for idx, parts in assigned.items() if parts}
    if out:
        return out
    overlap_scores = []
    for idx in ordered:
        cbox = columns[idx]["box"]
        overlap_scores.append((_overlap_len(x0, x1, cbox[0], cbox[2]), idx))
    _score, best = max(overlap_scores, key=lambda item: item[0])
    return {best: clean}


def _column_indexes_for_block(box, columns):
    x0, _y0, x1, _y1 = box
    center = (x0 + x1) / 2.0
    indexes = []
    for idx, col in enumerate(columns):
        cbox = col["box"]
        overlap = _overlap_len(x0, x1, cbox[0], cbox[2]) / max(1.0, x1 - x0)
        if overlap >= 0.12 or cbox[0] <= center <= cbox[2]:
            indexes.append(idx)
    if not indexes:
        best = _best_band(box, [c["box"] for c in columns], True, minimum=0.01)
        if best is not None:
            indexes = [best]
    return indexes


def _fill_cells(blocks, crop_rect, rows, columns, width, height):
    parts = [[[] for _col in columns] for _row in rows]
    used_blocks = 0
    for order, block in enumerate(blocks or []):
        text = str((block or {}).get("text") or "").strip()
        if not text:
            continue
        box = _local_box(block, crop_rect, width, height)
        if box is None:
            continue
        row = _best_band(box, [r["box"] for r in rows], False)
        if row is None:
            continue
        col_indexes = _column_indexes_for_block(box, columns)
        if not col_indexes:
            continue
        assigned = _split_text_across_columns(text, box, columns, col_indexes)
        if not assigned:
            continue
        used_blocks += 1
        for col, piece in assigned.items():
            if 0 <= row < len(parts) and 0 <= col < len(columns) and piece:
                parts[row][col].append((box[1], box[0], order, piece))

    grid = []
    for row_parts in parts:
        grid.append([
            " ".join(piece for _y, _x, _order, piece in sorted(cell_parts)).strip()
            for cell_parts in row_parts
        ])
    return grid, used_blocks



def _drop_empty(grid):
    """Trim empty edge columns while preserving meaningful interior blanks."""
    if not grid:
        return grid
    nonempty = [c for c in range(len(grid[0])) if any(row[c].strip() for row in grid)]
    if not nonempty:
        return []
    left, right = min(nonempty), max(nonempty)
    return [[row[c] for c in range(left, right + 1)] for row in grid]


def build_table_from_grid(grid, header_count=1, title=""):
    grid = _drop_empty(grid)
    if not grid or len(grid[0]) < 2:
        return None
    width = len(grid[0])
    if header_count <= 0:
        header = ["Column %d" % (col + 1) for col in range(width)]
        data = grid
    else:
        if len(grid) < 2:
            return None
        header_count = min(header_count, len(grid) - 1)
        header = []
        for col in range(width):
            pieces = [grid[r][col].strip() for r in range(header_count) if grid[r][col].strip()]
            header.append(" ".join(pieces).strip())
        data = grid[header_count:]
    rows = [row[:] for row in data if any(cell.strip() for cell in row)]
    rows = [row + [""] * (width - len(row)) for row in rows]
    if not rows or not any(header):
        return None
    return {"title": str(title or ""), "header": header, "rows": rows}


def _header_row_count(header_dets, rows):
    """One when detector evidence places a header band over the first row."""
    if not rows:
        return 0
    first = rows[0]["box"]
    center_y = (first[1] + first[3]) / 2.0
    for det in header_dets:
        box = det["box"]
        if box[1] <= center_y <= box[3] and min(first[2], box[2]) > max(first[0], box[0]):
            return 1
    return 0


def extract_table_from_crop(data_url, ocr_blocks, crop_rect):
    """Reconstruct one circled table. Returns {table, meta} or None.

    The input OCR blocks must already be authorized to the crop. Their boxes
    are display-normalized, while the model sees crop pixels; crop_rect is the
    single projection between those coordinate systems.
    """
    if not isinstance(crop_rect, dict) or not isinstance(ocr_blocks, list):
        return None
    img = decode_data_url(data_url)
    if img is None:
        return None
    started = time.perf_counter()
    dets, inference_ms = detect_structure(img)
    if not dets:
        return None
    rows = sorted((d for d in dets if d["label"] == "table row"), key=lambda d: d["box"][1])
    columns = sorted((d for d in dets if d["label"] == "table column"), key=lambda d: d["box"][0])
    # Honeycomb's lesson table schema has one header row. Detector header
    # bands can cover several physical rows on simple ruled tables, so overlap
    # with the first physical row is the portable header test. Without that
    # evidence the first row is data and generated column names preserve it.
    header_count = _header_row_count(
        [d for d in dets if d["label"] == "table column header"],
        rows,
    )
    minimum_rows = 2 if header_count else 1
    if len(rows) < minimum_rows or len(columns) < 2:
        return None
    width, height = img.size
    grid, used_blocks = _fill_cells(ocr_blocks, crop_rect, rows, columns, width, height)
    table = build_table_from_grid(grid, header_count=header_count)
    if table is None:
        return None

    if header_count:
        total_cells = len(table["header"]) * (len(table["rows"]) + 1)
        filled = sum(1 for cell in table["header"] if cell.strip())
    else:
        total_cells = len(table["header"]) * len(table["rows"])
        filled = 0
    filled += sum(1 for row in table["rows"] for cell in row if cell.strip())
    if filled < min(total_cells, max(3, int(total_cells * 0.25))):
        return None

    elapsed_ms = (time.perf_counter() - started) * 1000.0
    result = {
        "table": table,
        "meta": {
            "model": MODEL_REPO,
            "license": MODEL_LICENSE,
            "rows": len(table["rows"]),
            "columns": len(table["header"]),
            "header_rows": header_count,
            "cells_filled": filled,
            "cells_total": total_cells,
            "ocr_blocks_used": used_blocks,
            "detections": len(dets),
            "inference_ms": round(inference_ms, 1),
            "elapsed_ms": round(elapsed_ms, 1),
        },
    }
    return result
