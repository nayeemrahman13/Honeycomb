"""Optional local inference for the circled-content classifier.

The production path intentionally has no hard dependency on torch, ONNX or
Pillow. If the model artifact or runtime packages are absent, callers receive
None and keep Honeycomb's prior routing behavior.
"""

import base64
import hashlib
import io
import json
import math
import os
import threading
from pathlib import Path

from .labels import LABELS, PIXELS_REQUIRED

MODEL_PATH = Path(__file__).with_name("model.onnx")
META_PATH = Path(__file__).with_name("model_meta.json")
IMAGE_SIZE = 224
_CACHE_LIMIT = 128

_lock = threading.Lock()
_session = None
_session_error = ""
_cache = {}
_cache_order = []


def _enabled():
    return os.environ.get("HONEYCOMB_CROP_CLASSIFIER", "1").strip().lower() not in ("0", "false", "off", "no")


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
    """Return classifier availability without raising; useful for health checks."""
    with _lock:
        ok = _load_session() is not None
        meta = {}
        if META_PATH.exists():
            try:
                meta = json.loads(META_PATH.read_text())
            except Exception:
                meta = {}
        return {
            "available": ok,
            "error": "" if ok else _session_error,
            "model_path": str(MODEL_PATH),
            "model_size_bytes": MODEL_PATH.stat().st_size if MODEL_PATH.exists() else 0,
            "labels": meta.get("labels", LABELS),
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


def letterbox(img, size=IMAGE_SIZE, fill=(255, 255, 255)):
    from PIL import Image
    w, h = img.size
    if w <= 0 or h <= 0:
        raise ValueError("empty image")
    scale = min((size - 8) / float(w), (size - 8) / float(h))
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = img.resize((nw, nh), Image.Resampling.BILINEAR)
    out = Image.new("RGB", (size, size), fill)
    out.paste(resized, ((size - nw) // 2, (size - nh) // 2))
    return out


def input_size():
    try:
        if META_PATH.exists():
            return int(json.loads(META_PATH.read_text()).get("input_size") or IMAGE_SIZE)
    except Exception:
        pass
    return IMAGE_SIZE


def preprocess(img):
    import numpy as np
    img = letterbox(img, input_size())
    arr = np.asarray(img, dtype=np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    return arr.transpose(2, 0, 1)[None, :, :, :]


def _softmax(logits):
    mx = max(logits)
    exps = [math.exp(float(x) - mx) for x in logits]
    total = sum(exps) or 1.0
    return [x / total for x in exps]


def _cache_key(data_url):
    return hashlib.sha256(data_url.encode("utf-8", "ignore")).hexdigest()


def classify_data_url(data_url):
    """Classify one authorized crop data URL, or return None when unavailable.

    Results are cached by image content hash because the planner asks about the
    same crop more than once while building normal and quick payloads.
    """
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return None
    key = _cache_key(data_url)
    with _lock:
        cached = _cache.get(key)
    if cached is not None:
        return dict(cached)
    img = decode_data_url(data_url)
    if img is None:
        return None
    with _lock:
        session = _load_session()
    if session is None:
        return None
    try:
        import numpy as np
        input_name = session.get_inputs()[0].name
        logits = session.run(None, {input_name: preprocess(img)})[0][0]
        probs = _softmax([float(x) for x in logits])
    except Exception:
        return None
    best = max(range(len(probs)), key=lambda i: probs[i])
    label = LABELS[best] if best < len(LABELS) else "mixed"
    probability_map = {LABELS[i]: float(probs[i]) for i in range(min(len(LABELS), len(probs)))}
    pixels_probability = sum(prob for name, prob in probability_map.items() if PIXELS_REQUIRED.get(name, True))
    result = {
        "label": label,
        "confidence": float(probs[best]),
        "pixels_required": bool(PIXELS_REQUIRED.get(label, True)),
        "pixels_probability": float(pixels_probability),
        "probabilities": probability_map,
    }
    with _lock:
        _cache[key] = result
        _cache_order.append(key)
        while len(_cache_order) > _CACHE_LIMIT:
            old = _cache_order.pop(0)
            _cache.pop(old, None)
    return dict(result)
