"""Pure-stdlib client for Honeycomb's Modal FLUX.1-schnell illustration service.

Reads endpoint configuration from ``HONEYCOMB_IMAGE_ENDPOINT`` or
``~/.config/honeycomb/modal_image.json``, enforces HTTPS ``*.modal.run`` /
``*.modal.direct`` SSRF validation, applies Living Notebook art direction,
respects ``HONEYCOMB_CANVAS_OFFLINE``, and caches generated WebP images in a
thread-safe 64-entry LRU and on disk under ``~/.cache/honeycomb/illustrations/``.
"""

from __future__ import annotations

import base64
from collections import OrderedDict
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

CONFIG_PATH = Path.home() / ".config" / "honeycomb" / "modal_image.json"
CACHE_DIR = Path.home() / ".cache" / "honeycomb" / "illustrations"
MAX_MEMORY_CACHE = 64
DEFAULT_STEPS = 4
DEFAULT_MODEL = "FLUX.1-schnell"
DEFAULT_STYLE = "editorial_ink"
DEFAULT_TONE = "light"
DEFAULT_ASPECT = "4:3"

ASPECT_DIMENSIONS: dict[str, tuple[int, int]] = {
    "4:3": (640, 480),
    "16:9": (768, 432),
    "1:1": (512, 512),
}

_MODAL_HOST_RE = re.compile(
    r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+modal\.(?:run|direct)$"
)

_OFFLINE_VALUES = frozenset({"1", "true", "yes", "on"})

_STYLE_DIRECTIVES: dict[str, str] = {
    "editorial_ink": "clean editorial ink and matte gouache diagram, crisp outlines",
    "watercolor": "scientific notebook watercolor wash, fine sepia ink outlines",
    "cutaway": "flat 2D side cross-section cutaway diagram, crisp ink outlines, gouache fills",
    "chalkboard": "clean chalk and pastel diagram, crisp strokes, soft rim glow",
    "storybook": "warm editorial storybook gouache illustration, crisp ink outlines",
}

_TONE_DIRECTIVES: dict[str, str] = {
    "light": "warm cream #fffefa paper background",
    "dark": "deep slate #161b24 chalkboard background",
}

_ANTI_TEXT_DIRECTIVE = (
    "NO text, NO letters, NO numbers, NO words, NO labels, "
    "NO watermarks, NO legends, NO arrows with text."
)

_cache_lock = threading.Lock()
_memory_cache: OrderedDict[str, dict] = OrderedDict()


class _RejectRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Refuse HTTP redirects so SSRF validation cannot be bypassed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(
            req.full_url,
            code,
            "redirects are disallowed",
            headers,
            fp,
        )


def _build_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if os.path.isfile("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


_HTTPS_OPENER = urllib.request.build_opener(
    urllib.request.HTTPSHandler(context=_build_ssl_context()),
    _RejectRedirectHandler(),
)


def _is_offline() -> bool:
    return os.environ.get("HONEYCOMB_CANVAS_OFFLINE", "").strip().lower() in _OFFLINE_VALUES


def _validate_endpoint_url(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned or any(ord(ch) < 32 or ch.isspace() for ch in cleaned):
        return None
    try:
        parsed = urllib.parse.urlsplit(cleaned)
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme.lower() != "https":
        return None
    if parsed.username is not None or parsed.password is not None:
        return None
    host = (parsed.hostname or "").lower()
    if not host or not _MODAL_HOST_RE.fullmatch(host):
        return None
    if port not in (None, 443):
        return None
    return cleaned


def _read_config_file() -> dict:
    try:
        raw = CONFIG_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _load_endpoint_settings() -> tuple[str | None, str, str]:
    """Return ``(validated_url, provider, token)``."""
    env_url = os.environ.get("HONEYCOMB_IMAGE_ENDPOINT")
    env_token = os.environ.get("HONEYCOMB_IMAGE_TOKEN", "").strip()

    if env_url is not None and env_url.strip():
        validated = _validate_endpoint_url(env_url)
        provider = "modal" if validated else "none"
        return validated, provider, env_token

    cfg = _read_config_file()

    validated = _validate_endpoint_url(cfg.get("url"))
    raw_provider = cfg.get("provider")
    if validated:
        provider = (
            raw_provider.strip().lower()
            if isinstance(raw_provider, str) and raw_provider.strip()
            else "modal"
        )
    else:
        provider = "none"
    cfg_token = cfg.get("token", "")
    token = env_token or (cfg_token.strip() if isinstance(cfg_token, str) else "")
    return validated, provider, token


def is_configured() -> bool:
    """Return True when a valid HTTPS Modal image endpoint is configured."""
    url, _provider, _token = _load_endpoint_settings()
    return url is not None


def provider_name() -> str:
    """Return the configured image provider name (e.g. ``'modal'``) or ``'none'``."""
    _url, provider, _token = _load_endpoint_settings()
    return provider


def _normalize_style(style: str) -> str:
    key = (style or DEFAULT_STYLE).strip().lower()
    return key if key in _STYLE_DIRECTIVES else DEFAULT_STYLE


def _normalize_tone(tone: str) -> str:
    key = (tone or DEFAULT_TONE).strip().lower()
    return key if key in _TONE_DIRECTIVES else DEFAULT_TONE


def _normalize_aspect(aspect: str) -> str:
    key = (aspect or DEFAULT_ASPECT).strip()
    return key if key in ASPECT_DIMENSIONS else DEFAULT_ASPECT


def _normalize_prompt(prompt: str) -> str:
    return " ".join(prompt.strip().split())


def build_styled_prompt(
    prompt: str,
    style: str = DEFAULT_STYLE,
    tone: str = DEFAULT_TONE,
) -> str:
    """Wrap a subject prompt with Honeycomb's Living Notebook art direction."""
    subject = _normalize_prompt(prompt if isinstance(prompt, str) else "")
    style_key = _normalize_style(style)
    tone_key = _normalize_tone(tone)

    # Chalkboard style naturally pairs with dark slate if caller left tone default?
    # Respect the caller's explicit tone strictly so light/dark always match UI state.
    parts = [
        f"{_STYLE_DIRECTIVES[style_key]}, {_TONE_DIRECTIVES[tone_key]}: {subject}.",
        _ANTI_TEXT_DIRECTIVE,
    ]
    return " ".join(parts)


def _cache_key(prompt: str, style: str, tone: str, aspect: str) -> str:
    canonical = json.dumps(
        {
            "prompt": _normalize_prompt(prompt).lower(),
            "style": _normalize_style(style),
            "tone": _normalize_tone(tone),
            "aspect": _normalize_aspect(aspect),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_image_entry(entry: object) -> dict | None:
    if not isinstance(entry, dict):
        return None
    mime = entry.get("mime")
    b64 = entry.get("b64")
    width = entry.get("width")
    height = entry.get("height")
    model = entry.get("model")
    if not isinstance(mime, str) or not mime.startswith("image/"):
        return None
    if not isinstance(b64, str) or not b64.strip():
        return None
    if isinstance(width, bool) or not isinstance(width, int) or width <= 0:
        return None
    if isinstance(height, bool) or not isinstance(height, int) or height <= 0:
        return None
    model_str = model.strip() if isinstance(model, str) and model.strip() else DEFAULT_MODEL
    return {
        "mime": mime,
        "b64": b64,
        "width": width,
        "height": height,
        "model": model_str,
    }


def _format_success(entry: dict, *, elapsed_ms: float, cached: bool) -> dict:
    return {
        "ok": True,
        "data_url": f"data:{entry['mime']};base64,{entry['b64']}",
        "mime": entry["mime"],
        "width": entry["width"],
        "height": entry["height"],
        "elapsed_ms": round(elapsed_ms, 2),
        "cached": cached,
        "model": entry["model"],
    }


def _memory_get(key: str) -> dict | None:
    with _cache_lock:
        entry = _memory_cache.get(key)
        if entry is None:
            return None
        _memory_cache.move_to_end(key)
        return dict(entry)


def _memory_put(key: str, entry: dict) -> None:
    with _cache_lock:
        _memory_cache[key] = dict(entry)
        _memory_cache.move_to_end(key)
        while len(_memory_cache) > MAX_MEMORY_CACHE:
            _memory_cache.popitem(last=False)


def _disk_path(key: str) -> Path:
    return CACHE_DIR / f"{key}.json"


def _disk_get(key: str) -> dict | None:
    path = _disk_path(key)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    validated = _validate_image_entry(raw)
    if validated is None:
        return None
    return validated


def _disk_put(key: str, entry: dict) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        target = _disk_path(key)
        fd, tmp_name = tempfile.mkstemp(dir=CACHE_DIR, prefix=f".{key}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(entry, fh, separators=(",", ":"))
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    except OSError:
        pass


def resolve_cached(
    prompt: str,
    *,
    style: str = DEFAULT_STYLE,
    tone: str = DEFAULT_TONE,
    aspect: str = DEFAULT_ASPECT,
) -> dict | None:
    """Return a cached illustration result without making any network call."""
    if not isinstance(prompt, str) or not prompt.strip():
        return None
    t0 = time.perf_counter()
    key = _cache_key(prompt, style, tone, aspect)
    entry = _memory_get(key)
    if entry is None:
        entry = _disk_get(key)
        if entry is None:
            return None
        _memory_put(key, entry)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _format_success(entry, elapsed_ms=elapsed_ms, cached=True)


def _sanitize_error(msg: str, token: str) -> str:
    if token and token in msg:
        msg = msg.replace(token, "[redacted]")
    return msg


def _parse_response_payload(raw_bytes: bytes) -> tuple[dict | None, str | None]:
    try:
        payload = json.loads(raw_bytes.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None, "invalid json response"
    if not isinstance(payload, dict):
        return None, "response payload must be an object"
    if payload.get("ok") is not True:
        err = payload.get("error")
        return None, str(err) if err else "remote generation failed"
    entry = _validate_image_entry(payload)
    if entry is None:
        return None, "malformed image response"
    try:
        decoded = base64.b64decode(entry["b64"], validate=True)
    except (ValueError, base64.binascii.Error):
        return None, "invalid base64 image payload"
    if not decoded:
        return None, "empty image payload"
    return entry, None


def generate_illustration(
    prompt: str,
    *,
    style: str = DEFAULT_STYLE,
    tone: str = DEFAULT_TONE,
    aspect: str = DEFAULT_ASPECT,
    seed: int | None = None,
    timeout_s: float = 25.0,
    use_cache: bool = True,
) -> dict:
    """Generate (or retrieve from cache) a Living Notebook WebP illustration.

    Never raises on network, HTTP, timeout, config, or malformed response errors.
    """
    t0 = time.perf_counter()
    if not isinstance(prompt, str) or not prompt.strip():
        return {
            "ok": False,
            "error": "empty prompt",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    norm_style = _normalize_style(style)
    norm_tone = _normalize_tone(tone)
    norm_aspect = _normalize_aspect(aspect)

    if use_cache:
        hit = resolve_cached(
            prompt,
            style=norm_style,
            tone=norm_tone,
            aspect=norm_aspect,
        )
        if hit is not None:
            return hit

    if _is_offline():
        return {
            "ok": False,
            "error": "offline",
            "offline": True,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    url, _provider, token = _load_endpoint_settings()
    if not url:
        return {
            "ok": False,
            "error": "image endpoint not configured",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    width, height = ASPECT_DIMENSIONS[norm_aspect]
    styled_prompt = build_styled_prompt(prompt, style=norm_style, tone=norm_tone)
    body = {
        "prompt": styled_prompt,
        "style": norm_style,
        "tone": norm_tone,
        "width": width,
        "height": height,
        "steps": DEFAULT_STEPS,
        "seed": seed,
    }
    encoded_body = json.dumps(body, ensure_ascii=False).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Honeycomb/1.0",
    }
    if token:
        headers["X-Honeycomb-Token"] = token

    req = urllib.request.Request(url, data=encoded_body, headers=headers, method="POST")

    try:
        with _HTTPS_OPENER.open(req, timeout=timeout_s) as resp:
            raw = resp.read()
    except urllib.error.HTTPError as exc:
        err_detail = f"http {exc.code}"
        return {
            "ok": False,
            "error": _sanitize_error(err_detail, token),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    except urllib.error.URLError as exc:
        err_detail = f"network error: {exc.reason}"
        return {
            "ok": False,
            "error": _sanitize_error(err_detail, token),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    except TimeoutError:
        return {
            "ok": False,
            "error": "timeout",
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }
    except Exception as exc:
        return {
            "ok": False,
            "error": _sanitize_error(f"request error: {type(exc).__name__}", token),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    entry, parse_error = _parse_response_payload(raw)
    if entry is None:
        return {
            "ok": False,
            "error": _sanitize_error(parse_error or "invalid response", token),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    if use_cache:
        key = _cache_key(prompt, norm_style, norm_tone, norm_aspect)
        _memory_put(key, entry)
        _disk_put(key, entry)

    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return _format_success(entry, elapsed_ms=elapsed_ms, cached=False)
