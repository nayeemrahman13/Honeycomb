"""Honeycomb Marginalia Reader & Chrome Extension live streaming backend.

Pure Python stdlib (ThreadingHTTPServer). Supports Fireworks Nexus Auto (including
Canvas v2 pinned lesson models) and Modal chat completions.
"""
import argparse
import codecs
from concurrent.futures import ThreadPoolExecutor, as_completed
import hmac
import http.client
import inference
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import inspect
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import ssl
import sys
import threading
import time
import traceback

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import decision
import nexus_transport
import render
from ask import resolve_ask
from rich_nexus import (
    ITEM_COUNTS,
    KINDS,
    ProviderAttemptBlocked,
    ProviderAttemptBlockedError,
    ProviderAttemptGuard,
    RESPONSE_FORMAT,
    RichNexus,
    SYSTEM_PROMPT,
    THEMES,
    default_attempt_guard,
    validate_rich_plan,
)
from svg_lint import lint_svg

MAX_BODY_BYTES = 16 * 1024 * 1024  # 16 MB cap for JSON request bodies
MAX_JSON_BODY_BYTES = 1_048_576  # 1 MB cap for non-screen JSON endpoints

# Sentinel returned by _read_json() when Content-Length exceeds the cap.
TOO_LARGE = object()

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

# Upstream SSE guards: abort a malformed/huge upstream instead of growing forever.
MAX_UPSTREAM_SSE_BUF = 1 * 1024 * 1024
MAX_UPSTREAM_CONTENT = 256 * 1024

# Per-connection socket timeout (idle keep-alive / slowloris protection).
SOCKET_TIMEOUT_S = 120

ALLOWED_IMAGE_MIMES = frozenset({"image/jpeg", "image/png", "image/webp", "image/gif"})

# Random per-process identity advertised on /api/health.  The launcher captures
# it after verifying capabilities and hands it to the native app, which requires
# /health's instance_id to match before enabling the native bridge.
_INSTANCE_ID = os.urandom(8).hex()

# Projection-rounding tolerance (normalized units, per side) when authorizing
# OCR blocks that lie inside a requested crop rectangle.
CROP_BLOCK_TOLERANCE = 0.02

# Control keys a follow-up may carry.  Placement/geometry data is never
# accepted or persisted (see _sanitize_controls).
_CONTROL_ALLOWED_KEYS = frozenset({
    "step", "step_index", "order", "event_order", "row", "variant",
    "selected", "selected_id", "selected_ids", "part", "part_id", "focus",
})
_CONTROL_PLACEMENT_KEYS = frozenset({
    "x", "y", "w", "h", "rect", "pointer", "pointers", "position", "pos",
    "slot", "viewport", "geometry", "free_zones", "obstacles", "crop",
    "crop_rect", "anchor_rect", "display_id", "generation", "width", "height",
    "left", "top", "bounds", "bbox", "zone", "zones",
})


class OfflineModeError(RuntimeError):
    """Raised when a live model call is attempted while offline mode is on."""


def _offline_mode():
    return _flag_enabled("HONEYCOMB_CANVAS_OFFLINE")


def _sanitize_controls(raw):
    """Keep only small semantic control scalars; drop placement/unknown keys."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, value in list(raw.items())[:16]:
        if not isinstance(key, str):
            continue
        k = key.strip()[:32]
        if not k or k not in _CONTROL_ALLOWED_KEYS or k.lower() in _CONTROL_PLACEMENT_KEYS:
            continue
        if isinstance(value, bool):
            out[k] = value
        elif isinstance(value, int):
            out[k] = value
        elif isinstance(value, float):
            if math.isfinite(value):
                out[k] = value
        elif isinstance(value, str):
            out[k] = value[:64]
        elif isinstance(value, list) and len(value) <= 16:
            vals = []
            ok = True
            for item in value:
                if isinstance(item, bool):
                    vals.append(item)
                elif isinstance(item, int):
                    vals.append(item)
                elif isinstance(item, float):
                    if math.isfinite(item):
                        vals.append(item)
                    else:
                        ok = False
                        break
                elif isinstance(item, str):
                    vals.append(item[:32])
                else:
                    ok = False
                    break
            if ok:
                out[k] = vals
    return out


def _sanitize_lesson_params(raw):
    """Keep finite numeric scalars keyed by lesson-declared param ids.

    Unlike v1 controls (a fixed whitelist), a v2 lesson declares its own
    param names, so any contract-shaped id is accepted — but only finite
    numbers survive, and geometry/placement key names stay excluded.
    """
    if not isinstance(raw, dict):
        return {}
    out = {}
    for key, value in list(raw.items())[:16]:
        if not isinstance(key, str):
            continue
        k = key.strip()[:32]
        if not k or k in _CONTROL_PLACEMENT_KEYS:
            continue
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", k):
            continue
        if isinstance(value, bool):
            continue
        if isinstance(value, (int, float)) and math.isfinite(value):
            out[k] = value
    return out


def _authorize_crop_rect(raw):
    """Validate a required normalized crop rect; returns dict or None."""
    if not isinstance(raw, dict):
        return None
    vals = []
    for field in ("x", "y", "w", "h"):
        v = raw.get(field)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            return None
        fv = float(v)
        if not math.isfinite(fv):
            return None
        vals.append(fv)
    x, y, w, h = vals
    eps = 1e-6
    if w <= 0 or h <= 0 or x < -eps or y < -eps or x + w > 1 + eps or y + h > 1 + eps:
        return None
    return {"x": x, "y": y, "w": w, "h": h}


def _authorized_crop_blocks(blocks, crop, tolerance=CROP_BLOCK_TOLERANCE):
    """Filter OCR blocks to those contained in `crop` within tolerance."""
    if not isinstance(crop, dict):
        return []
    try:
        cx, cy, cw, ch = (float(crop["x"]), float(crop["y"]), float(crop["w"]), float(crop["h"]))
    except (KeyError, TypeError, ValueError):
        return []
    x0, y0 = cx - tolerance, cy - tolerance
    x1, y1 = cx + cw + tolerance, cy + ch + tolerance
    out = []
    for b in blocks or []:
        if not isinstance(b, dict):
            continue
        try:
            bx, by = float(b["x"]), float(b["y"])
            bw, bh = float(b["w"]), float(b["h"])
        except (KeyError, TypeError, ValueError):
            continue
        if not all(math.isfinite(v) for v in (bx, by, bw, bh)):
            continue
        if bx < x0 or by < y0 or bx + bw > x1 or by + bh > y1:
            continue
        out.append(b)
    return out


def _is_draw_request(payload):
    """True when a region request carries user ink / a drawing."""
    if not isinstance(payload, dict):
        return False
    if payload.get("has_user_ink") is True:
        return True
    mode = payload.get("mode")
    if isinstance(mode, str) and mode.strip().lower() in ("draw", "ink"):
        return True
    for key in ("draw", "ink"):
        val = payload.get(key)
        if val is True or (isinstance(val, dict) and bool(val)) or (isinstance(val, list) and bool(val)):
            return True
    return False


def _crop_data_url(payload, crop_b64):
    """Return the crop capture as a data URL (never widened beyond the crop)."""
    raw = str(crop_b64 or "").strip()
    if not raw:
        return ""
    if raw.startswith("data:image/"):
        return raw
    mime = str(payload.get("mime") or "image/jpeg").strip().lower()
    if mime not in ALLOWED_IMAGE_MIMES:
        mime = "image/jpeg"
    return f"data:{mime};base64,{raw}"


def _reconstruct_circled_table(payload, crop_b64, ocr_blocks, crop_rect):
    """Reconstruct rows/columns when the local crop router says this is a table.

    Both models are local and optional. A non-table crop costs no table-model
    inference; when either model is unavailable this returns None and the
    request follows the previous loose-OCR path.
    """
    try:
        data_url = _crop_data_url(payload, crop_b64)
        if not data_url:
            return None
        from crop_classifier.inference import classify_data_url
        classification = classify_data_url(data_url)
        result = {"classification": classification, "reconstruction": None}
        if not classification or classification.get("label") != "table":
            return result
        from table_structure.inference import extract_table_from_crop
        result["reconstruction"] = extract_table_from_crop(data_url, ocr_blocks, crop_rect)
        return result
    except Exception:
        return None

# Endpoints that capture, store or forward screen pixels / OCR text. Browser
# extensions may only reach them when their id is pinned via
# HONEYCOMB_EXTENSION_IDS (the bundled extension never calls them).
SCREEN_ENDPOINTS = frozenset({
    "/api/screen-snapshot",
    "/api/capture-local-screen",
    "/api/swarm-screen",
    "/api/swarm-region",
    "/api/swarm-autopilot",
    "/api/lesson/illustration",
})


def _env_list(name):
    raw = os.environ.get(name, "")
    return frozenset(
        s.strip().rstrip("/").lower() for s in raw.split(",") if s.strip()
    )


def _flag_enabled(name):
    """True when an opt-in rollout switch env var is set to 1/true/yes/on."""
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


# ---------------------------------------------------------------------------
# Intelligent Canvas v1 (negotiated per request; HONEYCOMB_CANVAS=1)
# ---------------------------------------------------------------------------
# The Canvas v1 path rides the existing guarded /api/swarm-screen and
# /api/swarm-region routes when the server advertises `canvas_v1` on
# /api/health and a request carries `canvas_v: 1` plus a fresh `request_id`.
# /api/canvas is reserved for a future dedicated alias; legacy routes and
# fields are preserved unchanged for old clients.

CANVAS_MAX_REQUEST_ID = 128
CANVAS_SESSION_TTL_S = 600.0


class _RequestIdLedger:
    """Bounded set of seen canvas request IDs (freshness guard)."""

    def __init__(self, max_items=2048):
        self._lock = threading.Lock()
        self._seen = {}
        self.max_items = max_items

    def claim(self, rid):
        with self._lock:
            if rid in self._seen:
                return False
            self._seen[rid] = time.time()
            while len(self._seen) > self.max_items:
                self._seen.pop(next(iter(self._seen)))
            return True

    def clear(self):
        with self._lock:
            self._seen.clear()


class _CanvasSessionStore:
    """In-memory, bounded, TTL'd prior-explanation context per Lens session.

    Each session has a single active writer token (the newest request id).  A
    request claims ownership when it starts; a superseded request's completion
    is rejected instead of overwriting the newer prior.  Revoking a session
    (Clear/Dismiss) deletes the prior and the owner, so an in-flight request
    cannot re-create it.
    """

    def __init__(self, max_items=32, ttl_seconds=CANVAS_SESSION_TTL_S):
        self._lock = threading.Lock()
        self._items = {}
        self._owners = {}
        self.max_items = max_items
        self.ttl_seconds = ttl_seconds

    def claim(self, session_id, token):
        """Make `token` the active writer for `session_id`; returns previous token."""
        with self._lock:
            prev = self._owners.pop(session_id, None)
            self._owners[session_id] = token
            while len(self._owners) > self.max_items:
                old = next(iter(self._owners))
                self._owners.pop(old, None)
                self._items.pop(old, None)
            return prev

    def is_owner(self, session_id, token):
        with self._lock:
            return self._owners.get(session_id) == token

    def put_prior(self, session_id, prior, token=None):
        now = time.time()
        entry = dict(prior or {})
        expires = entry.get("expires_at")
        if not isinstance(expires, (int, float)) or isinstance(expires, bool):
            expires = now + float(self.ttl_seconds)
        entry["expires_at"] = float(expires)
        entry["session_id"] = session_id
        with self._lock:
            if token is not None:
                if self._owners.get(session_id) != token:
                    return None  # superseded or revoked writer: never overwrite
            self._items.pop(session_id, None)
            self._items[session_id] = entry
            while len(self._items) > self.max_items:
                old = next(iter(self._items))
                self._items.pop(old, None)
                self._owners.pop(old, None)
        return dict(entry)

    def get_prior(self, session_id, now=None):
        """Return (prior, status) with status in {'ok', 'missing', 'expired'}."""
        now = time.time() if now is None else float(now)
        with self._lock:
            entry = self._items.get(session_id)
            if entry is None:
                return None, "missing"
            expires = entry.get("expires_at")
            if isinstance(expires, (int, float)) and now >= float(expires):
                self._items.pop(session_id, None)
                self._owners.pop(session_id, None)
                return None, "expired"
            return dict(entry), "ok"

    def revoke(self, session_id):
        """Delete the stored prior and ownership for `session_id`."""
        with self._lock:
            existed = self._items.pop(session_id, None) is not None
            self._owners.pop(session_id, None)
            return existed

    def drop(self, session_id):
        return self.revoke(session_id)

    def clear(self):
        with self._lock:
            self._items.clear()
            self._owners.clear()


_CANVAS_REQUESTS = _RequestIdLedger()
_CANVAS_SESSIONS = _CanvasSessionStore()
_CANVAS_CLIENT_OVERRIDE = None
_CANVAS_SCENE_LOCK = threading.Lock()
_CANVAS_SCENE_SEQ = [0]
_CANVAS_MODS = None
_CANVAS_MODS_LOCK = threading.Lock()


def _canvas_flag_on():
    return _flag_enabled("HONEYCOMB_CANVAS") or _flag_enabled("HONEYCOMB_CANVAS_OFFLINE")


def _canvas_v2_flag_on():
    """Canvas v2 (generative diagrams / teaching beats) is a separate switch:
    HONEYCOMB_CANVAS_V2=1 (offline mode implies it for local replay)."""
    return _flag_enabled("HONEYCOMB_CANVAS_V2") or _flag_enabled("HONEYCOMB_CANVAS_OFFLINE")


def _quick_explain_flag_on():
    """Quick Explain is an opt-in presentation/generation mode for v2 Circle.

    Advertised and honored only when both HONEYCOMB_QUICK_EXPLAIN and Canvas v2
    (HONEYCOMB_CANVAS_V2 or offline) are enabled. The default path is unchanged.
    """
    return _flag_enabled("HONEYCOMB_QUICK_EXPLAIN") and _canvas_v2_flag_on()


def _quick_writer_mode():
    """Return ``"brief"`` when the compact Quick Explain writer is enabled."""
    if not _quick_explain_flag_on():
        return "direct"
    if (
        os.getenv("HONEYCOMB_QUICK_WRITER", "").strip().lower() == "brief"
        or _flag_enabled("HONEYCOMB_QUICK_BRIEF")
    ):
        return "brief"
    return "direct"


def _adaptive_thinking_enabled():
    return (_flag_enabled("HONEYCOMB_ADAPTIVE_THINKING")
            and inference.PROVIDER == "modal"
            and _quick_writer_mode() == "brief" and not _offline_mode())


def _jev_enabled():
    if not _adaptive_thinking_enabled() or not _flag_enabled("HONEYCOMB_JEV_THINKING"):
        return False
    import jev_thinking
    return bool(jev_thinking.api_key())


_ROUTE_LOCK = threading.Lock()
_ROUTE_COUNTS = {}


def _record_route(source, low):
    key = source + ("_low" if low else "_none")
    with _ROUTE_LOCK:
        _ROUTE_COUNTS[key] = _ROUTE_COUNTS.get(key, 0) + 1
    return low


def _needs_low_effort(planner, context):
    if planner.quick_writer_mode(context) != "brief":
        return False
    if not _jev_enabled() or not planner.verified_crop(context):
        return _record_route("local", planner.quick_needs_reasoning(context))

    payload = planner.quick_brief_context_for_model(context)
    local = planner.quick_local_effort(payload)
    if local is not None:
        return _record_route("local", local)
    if not any(b["text"].strip() for b in payload["blocks"]):
        return _record_route("local", planner.quick_needs_reasoning(context))

    import jev_thinking
    decision = jev_thinking.decide(
        payload, jev_thinking.api_key(), _provider_guard())
    if decision is None:
        return _record_route("fallback", planner.quick_needs_reasoning(context))
    return _record_route("jev", decision)


def _canvas_negotiated(payload):
    """True only when the server switch is on AND the request opted in (v1)."""
    if not _canvas_flag_on():
        return False
    v = payload.get("canvas_v") if isinstance(payload, dict) else None
    return isinstance(v, int) and not isinstance(v, bool) and v == 1


def _canvas_negotiated_v2(payload):
    """True only when the v2 switch is on AND the request opted in with 2."""
    if not _canvas_v2_flag_on():
        return False
    v = payload.get("canvas_v") if isinstance(payload, dict) else None
    return isinstance(v, int) and not isinstance(v, bool) and v == 2


def _canvas_negotiated_version(payload):
    """1 for a v1-negotiated request, 2 for v2, 0 for legacy (no negotiation)."""
    if _canvas_negotiated_v2(payload):
        return 2
    if _canvas_negotiated(payload):
        return 1
    return 0


def _canvas_request_id(payload):
    """Validate + claim a fresh canvas request_id. Returns (rid, (status, body)|None)."""
    rid = payload.get("request_id") if isinstance(payload, dict) else None
    if not isinstance(rid, str) or not rid.strip() or len(rid) > CANVAS_MAX_REQUEST_ID:
        return None, (
            400,
            {
                "error": "canvas_v: 1 requires a non-empty request_id (max %d chars)" % CANVAS_MAX_REQUEST_ID,
                "code": "INVALID_REQUEST_ID",
            },
        )
    if not _CANVAS_REQUESTS.claim(rid):
        return None, (
            409,
            {
                "error": "request_id was already used; send a fresh request_id",
                "code": "DUPLICATE_REQUEST_ID",
            },
        )
    return rid, None


def _get_canvas_modules():
    """Lazily import the Canvas v1 contract/planner/render modules."""
    global _CANVAS_MODS
    with _CANVAS_MODS_LOCK:
        if _CANVAS_MODS is None:
            import canvas_contract
            import canvas_planner
            import canvas_render

            _CANVAS_MODS = {
                "contract": canvas_contract,
                "planner": canvas_planner,
                "render": canvas_render,
            }
        return _CANVAS_MODS


LESSON_MODS = None


def _get_lesson_modules():
    """Lazily import the Canvas v2 lesson contract/planner modules."""
    global LESSON_MODS
    if LESSON_MODS is None:
        import lesson_contract
        import lesson_planner

        LESSON_MODS = {"contract": lesson_contract, "planner": lesson_planner}
    return LESSON_MODS


def _get_image_gen():
    """Lazily import image_gen without failing when unavailable."""
    try:
        import image_gen

        return image_gen
    except Exception:
        return None


def _sanitize_tone(value):
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("light", "dark"):
            return v
    return None


def _lesson_model():
    if inference.PROVIDER == "modal":
        return inference.MODEL
    return os.getenv("HONEYCOMB_NEXUS_MODEL", "").strip() or "auto"


def _get_lesson_client(context):
    """Lesson planner client: test override, offline local planner, or Nexus.

    The provider stays swappable (any object with stream_json works — the
    buildathon uses RichNexusPlanClient over Nexus model="auto"). ``context``
    is the server-built lesson context (never the raw payload); a Quick
    Explain context gets that representation's output cap. Mock overrides are
    kept untouched.
    """
    override = _CANVAS_CLIENT_OVERRIDE
    if override is not None:
        if hasattr(override, "stream_json"):
            return override
        return override(context) if callable(override) else override
    if _offline_mode():
        return None  # deterministic local lesson, no model/network call
    planner = _get_canvas_modules()["planner"]
    lesson_planner = _get_lesson_modules()["planner"]
    max_tokens = lesson_planner.MAX_OUTPUT_TOKENS
    if lesson_planner.quick_explain_enabled(context):
        if _adaptive_thinking_enabled() and _needs_low_effort(lesson_planner, context):
            return planner.RichNexusPlanClient(
                _get_nexus(), model=_lesson_model(), reasoning_effort="low",
                max_tokens=lesson_planner.QUICK_REASONING_MAX_TOKENS,
            )
        max_tokens = lesson_planner.quick_output_token_cap(context)
    return planner.RichNexusPlanClient(_get_nexus(), model=_lesson_model(), max_tokens=max_tokens)


def _next_scene_id():
    with _CANVAS_SCENE_LOCK:
        _CANVAS_SCENE_SEQ[0] += 1
        return "s%d" % _CANVAS_SCENE_SEQ[0]


def _next_lesson_id():
    with _CANVAS_SCENE_LOCK:
        _CANVAS_SCENE_SEQ[0] += 1
        return "l%d" % _CANVAS_SCENE_SEQ[0]


def _get_canvas_client(payload):
    """Return the planner client: test override, offline local planner, or Nexus."""
    override = _CANVAS_CLIENT_OVERRIDE
    if override is not None:
        if hasattr(override, "stream_json"):
            return override
        return override(payload) if callable(override) else override
    if _offline_mode():
        return None  # deterministic local planning, no model/network call
    planner = _get_canvas_modules()["planner"]
    return planner.RichNexusPlanClient(_get_nexus())


def _canvas_session_key(payload, rid, followup=False, prior_request_id=None):
    """Resolve the session-store key for a canvas request.

    Prefer the client-supplied per-boot `session` id (falling back to the
    legacy `session_id`).  Without either, every request is its own ephemeral
    session keyed by its request_id; a follow-up may address its prior answer
    by `prior_request_id`.
    """
    for field in ("session", "session_id"):
        val = payload.get(field) if isinstance(payload, dict) else None
        if isinstance(val, str) and val.strip():
            return _clip_str(val, 128).strip(), False
    if followup:
        if isinstance(prior_request_id, str) and prior_request_id.strip():
            return _clip_str(prior_request_id, 128).strip(), True
        return None, False
    return rid, True


def _normalize_prior_for_store(planner, prior):
    """Persist only the planner-normalized prior representation."""
    try:
        norm_ctx = planner.normalize_context({
            "question": "",
            "blocks": [],
            "prior": prior,
            "controls": prior.get("controls") or {},
        })
        norm_prior = norm_ctx.get("prior") if isinstance(norm_ctx, dict) else None
        if isinstance(norm_prior, dict):
            merged = dict(norm_prior)
            for key in ("expires_at", "session_id", "request_id"):
                if key in prior:
                    merged[key] = prior[key]
            norm_controls = norm_ctx.get("controls")
            if isinstance(norm_controls, dict) and (norm_controls or not prior.get("controls")):
                merged["controls"] = _sanitize_controls(norm_controls)
            else:
                merged["controls"] = _sanitize_controls(merged.get("controls"))
            return merged
    except Exception:
        pass
    prior["controls"] = _sanitize_controls(prior.get("controls"))
    return prior


def _store_canvas_prior(ctx, result, payload, session_key, mods, token=None):
    """Persist bounded follow-up context for this session after a final plan."""
    if not session_key:
        return None
    planner = mods["planner"]
    sid = session_key
    plan = result.get("plan") or {}
    blocks = ctx.get("blocks") or []
    if not blocks and ctx.get("prior"):
        blocks = [
            {"id": s["id"], "text": s["text"]}
            for s in (ctx["prior"].get("source_snapshot") or [])
            if isinstance(s, dict) and isinstance(s.get("id"), str)
        ]
    sources = []
    for p in plan.get("parts") or []:
        if not isinstance(p, dict):
            continue
        for s in p.get("sources") or []:
            if isinstance(s, str) and s not in sources:
                sources.append(s)
    anchor = plan.get("anchor") or ""
    if anchor and anchor != "selection" and anchor not in sources:
        sources.insert(0, anchor)
    controls = _sanitize_controls(payload.get("controls"))
    basis = plan.get("basis")
    prior = {
        "answer": plan.get("answer") or "",
        "parts": plan.get("parts") or [],
        "part_ids": [p.get("id") for p in plan.get("parts") or [] if isinstance(p, dict) and p.get("id")],
        "controls": controls,
        "sources": sources[:16],
        "anchor": anchor,
        "basis": basis if basis in ("source", "inference", "illustration") else "inference",
        "source_snapshot": planner.source_snapshot(blocks),
        "request_id": result.get("request_id") or "",
        "session_id": sid,
    }
    prior = _normalize_prior_for_store(planner, prior)
    return _CANVAS_SESSIONS.put_prior(sid, prior, token=token)


def _store_lesson_prior(ctx, lesson, payload, session_key, token=None, request_id="", lesson_id=""):
    """Persist bounded follow-up context for a finalized v2 lesson.

    Only semantic lesson state survives: subject, beat ids/captions/bases/
    sources, current params, and the source snapshot — never geometry,
    pixels or raw captures.
    """
    if not session_key or not isinstance(lesson, dict):
        return None
    planner = _get_lesson_modules()["planner"]
    beats = []
    for beat in (lesson.get("beats") or [])[:12]:
        if not isinstance(beat, dict):
            continue
        beats.append({
            "id": str(beat.get("id") or ""),
            "caption": _clip_str(beat.get("caption"), 200),
            "basis": beat.get("basis") if beat.get("basis") in (
                "source", "background", "illustration", "interpretation"
            ) else "background",
            "sources": [s for s in (beat.get("sources") or []) if isinstance(s, str)][:8],
        })
    sources = []
    for beat in beats:
        for s in beat.get("sources") or []:
            if s not in sources:
                sources.append(s)
    anchor = lesson.get("anchor") or ""
    if anchor and anchor != "selection" and anchor not in sources:
        sources.insert(0, anchor)
    blocks = ctx.get("blocks") or []
    if not blocks and ctx.get("selection"):
        blocks = ctx.get("selection").get("ocr_blocks") or []
    prior = {
        "subject": _clip_str(lesson.get("subject"), 80),
        "beats": beats,
        "params": _sanitize_lesson_params(payload.get("params")),
        "sources": sources[:16],
        "anchor": anchor if isinstance(anchor, str) else "",
        "source_snapshot": [
            {"id": b.get("id"), "text": _clip_str(b.get("text"), 600)} for b in blocks[:24]
        ],
        "request_id": request_id or "",
        "lesson_id": lesson_id or "",
        "session_id": session_key,
    }
    table = planner.table_for_model(planner.source_table(ctx))
    if table is not None:
        prior["table"] = table
    return _CANVAS_SESSIONS.put_prior(session_key, prior, token=token)


def _split_host_port(value):
    """Split 'host[:port]' / '[v6]:port' into (lowercase host, port|None)."""
    value = (value or "").strip().lower()
    if value.startswith("["):
        end = value.find("]")
        if end == -1:
            return value, None
        host, rest = value[1:end], value[end + 1:]
        port = rest[1:] if rest.startswith(":") else ""
    elif value.count(":") == 1:
        host, port = value.split(":", 1)
    else:
        host, port = value, ""
    if port:
        if not port.isdigit():
            return host, -1
        return host, int(port)
    return host, None


def _is_trusted_origin(origin, port=None, screen=False):
    """True only for loopback HTTP origins (on `port`, when given) and extensions.

    - http://127.0.0.1|localhost|[::1] — must match `port` when it is known, so
      unrelated local web apps on other ports cannot drive this server.
    - chrome-extension://<id> — any id unless HONEYCOMB_EXTENSION_IDS pins a set;
      for `screen` endpoints an id must be pinned explicitly.
    - Exact origins listed in HONEYCOMB_ALLOWED_ORIGINS.
    """
    if not origin or origin == "null":
        return False
    origin = origin.strip().rstrip("/")
    if origin in _env_list("HONEYCOMB_ALLOWED_ORIGINS"):
        return True
    scheme, sep, rest = origin.partition("://")
    if not sep or not rest or "/" in rest or "@" in rest:
        return False
    scheme = scheme.lower()
    if scheme == "chrome-extension":
        pinned = _env_list("HONEYCOMB_EXTENSION_IDS")
        if pinned:
            return rest in pinned
        return not screen and bool(re.fullmatch(r"[a-p]{32}", rest))
    if scheme != "http":
        return False
    host, oport = _split_host_port(rest)
    if host not in LOOPBACK_HOSTS:
        return False
    if oport == -1:
        return False
    if port is not None and (oport or 80) != port:
        return False
    return True


def _is_allowed_host_header(host_header, extra_hosts=()):
    """DNS-rebinding guard: the Host header must name a loopback address."""
    if not host_header:
        return True  # HTTP/1.0 clients may omit Host; browsers never do.
    host, port = _split_host_port(host_header)
    if port == -1:
        return False
    return host in LOOPBACK_HOSTS or host in extra_hosts


def _is_loopback_bind(host):
    return host in LOOPBACK_HOSTS or host.startswith("127.")


def _clip_str(value, limit, default=""):
    """Coerce a payload field to a string capped at `limit` characters."""
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return default
    s = str(value)
    return s[:limit]


def _dict_list(value, limit):
    """Keep only dict entries of a list payload field, capped at `limit`."""
    if not isinstance(value, list):
        return []
    return [v for v in value[:limit] if isinstance(v, dict)]


def _safe_mime(value):
    m = str(value or "").strip().lower()
    return m if m in ALLOWED_IMAGE_MIMES else "image/jpeg"


def _safe_rect(value, default=None):
    if not isinstance(value, dict):
        return default
    out = {}
    for k in ("x", "y", "w", "h"):
        try:
            f = float(value.get(k))
        except (TypeError, ValueError):
            return default
        if f != f or f in (float("inf"), float("-inf")):
            return default
        out[k] = f
    return out


class _ClientGone(ConnectionError):
    """Raised by SSE emitters once the client has disconnected."""


def _safe_int(value, default, lo=None, hi=None):
    """Coerce a JSON payload field to int without raising on bad input.

    Falls back to `default` (then clamps into [lo, hi]) when the value is
    missing, non-numeric, or otherwise invalid, so handlers never 500.
    """
    try:
        out = int(value)
    except (TypeError, ValueError, OverflowError):
        try:
            out = int(float(value))
        except (TypeError, ValueError, OverflowError):
            return default
    if lo is not None:
        out = max(lo, out)
    if hi is not None:
        out = min(hi, out)
    return out

_API_KEY = None
_API_KEY_LOCK = threading.Lock()
_NEXUS_CLIENT = None
_NEXUS_LOCK = threading.Lock()
_DECISION_MOD = None
_DECISION_LOCK = threading.Lock()
_SWARM_MOD = None
_SWARM_LOCK = threading.Lock()


def _ssl_context():
    ctx = ssl.create_default_context()
    if os.path.isfile("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def _load_key():
    """Load the active provider key once (never logged)."""
    if _offline_mode():
        raise OfflineModeError(
            "offline mode is enabled (HONEYCOMB_CANVAS_OFFLINE=1); live model calls are disabled"
        )
    global _API_KEY
    with _API_KEY_LOCK:
        if _API_KEY is None:
            _API_KEY = inference.api_key()
        return _API_KEY


def _provider_guard():
    """Opt-in upstream attempt ceiling, shared by EVERY provider send path.

    The process-wide guard lives in rich_nexus.default_attempt_guard() and is
    configured by HONEYCOMB_PROVIDER_ATTEMPT_LIMIT (0 = off). Every RichNexus
    client (lessons, canvas, decision, ask) and the direct helpers below use
    it, so the cap holds and the /api/health ledger counts every send.
    """
    return default_attempt_guard()


def _get_nexus():
    """Return a warm, thread-safe RichNexus client singleton."""
    if _offline_mode():
        raise OfflineModeError(
            "offline mode is enabled (HONEYCOMB_CANVAS_OFFLINE=1); live model calls are disabled"
        )
    global _NEXUS_CLIENT
    with _NEXUS_LOCK:
        if _NEXUS_CLIENT is None:
            if "MODAL_LLM_BASE_URL" in os.environ or "MODAL_LLM_MODEL" in os.environ:
                _NEXUS_CLIENT = RichNexus(
                    timeout=25, pool_size=16, attempt_guard=_provider_guard()
                )
            else:
                _NEXUS_CLIENT = RichNexus(
                    _load_key(), timeout=25, pool_size=16, attempt_guard=_provider_guard()
                )
        return _NEXUS_CLIENT


# ---------------------------------------------------------------------------
# Warm one upstream connection (experiment: HONEYCOMB_WARM_CONNECTION=1)
# ---------------------------------------------------------------------------
# When Circle mode opens, open one TCP+TLS connection to the lesson upstream
# and hand it to the RichNexus pool so the first real lesson request skips
# handshake setup. Connection establishment only: no request bytes are sent,
# no capture and no generation. Off by default; off means no behavior change.
WARM_CONNECTION_FLAG = "HONEYCOMB_WARM_CONNECTION"
WARM_CONNECT_TIMEOUT_S = 3.0
WARM_IDLE_TIMEOUT_S = 15.0  # shorter than the nexus pool's 20s idle discard


def _warm_connection_enabled():
    return _flag_enabled(WARM_CONNECTION_FLAG)


class _ConnectionWarmer:
    """Keeps at most one established upstream connection warm for reuse.

    The connection is placed in the RichNexus connection pool, so the next
    lesson request borrows it instead of opening a cold socket. An unused
    connection is closed and removed from the pool after ``idle_timeout``.
    If the connection dies before use, RichNexus discards it and retries on a
    fresh cold connection. Never raises from :meth:`warm`.
    """

    def __init__(self, idle_timeout=WARM_IDLE_TIMEOUT_S, connect_timeout=WARM_CONNECT_TIMEOUT_S):
        self._lock = threading.Lock()
        self._idle_timeout = float(idle_timeout)
        self._connect_timeout = float(connect_timeout)
        self._conn = None
        self._pool = None
        self._timer = None
        self._status = "idle"
        self._warm_count = 0

    @property
    def status(self):
        with self._lock:
            return self._status

    def warm(self, nexus):
        """Open one connection and put it in the nexus pool. Never raises."""
        with self._lock:
            if self._conn is not None and self._is_warm_locked():
                self._status = "already_warm"
                self._reschedule_locked()
                return "already_warm"
            self._discard_locked()
            conn = None
            try:
                conn = nexus._new_conn()
                # Bound only the handshake; restore the nexus request timeout
                # before handing the socket over so streaming is unaffected.
                request_timeout = getattr(nexus, "_timeout", 25)
                conn.timeout = self._connect_timeout
                conn.connect()
                conn.timeout = request_timeout
                sock = getattr(conn, "sock", None)
                if sock is not None:
                    sock.settimeout(request_timeout)
                conn._hc_t = time.monotonic()
                pool = nexus._pool
                pool.put_nowait(conn)
            except Exception:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass
                self._status = "failed"
                return "failed"
            self._conn = conn
            self._pool = pool
            self._warm_count += 1
            self._status = "warmed"
            self._reschedule_locked()
            return "warmed"

    def _is_warm_locked(self):
        conn = self._conn
        if conn is None:
            return False
        if getattr(conn, "sock", None) is None:
            return False
        if time.monotonic() - getattr(conn, "_hc_t", 0.0) > self._idle_timeout:
            return False
        # If a request already borrowed it from the pool, it is no longer
        # ours to reuse.
        pool_queue = getattr(self._pool, "queue", None)
        if pool_queue is not None and conn not in pool_queue:
            return False
        return True

    def _reschedule_locked(self):
        if self._timer is not None:
            self._timer.cancel()
        timer = threading.Timer(self._idle_timeout, self._expire, args=(self._conn,))
        timer.daemon = True
        self._timer = timer
        timer.start()

    def _remove_from_pool_locked(self, conn):
        """Remove ``conn`` from our pool if still queued. True if it was there."""
        pool = self._pool
        if pool is None:
            return False
        kept = []
        found = False
        while True:
            try:
                item = pool.get_nowait()
            except queue.Empty:
                break
            if item is conn:
                found = True
            else:
                kept.append(item)
        for item in kept:
            try:
                pool.put_nowait(item)
            except queue.Full:
                try:
                    item.close()
                except Exception:
                    pass
        return found

    def _expire(self, conn):
        with self._lock:
            if self._conn is not conn:
                return
            self._conn = None
            self._timer = None
            self._status = "expired"
            if self._remove_from_pool_locked(conn):
                try:
                    conn.close()
                except Exception:
                    pass

    def _discard_locked(self):
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        conn = self._conn
        self._conn = None
        if conn is not None and self._remove_from_pool_locked(conn):
            try:
                conn.close()
            except Exception:
                pass
        self._pool = None


_CONNECTION_WARMER = _ConnectionWarmer()


def _warm_lesson_connection(nexus=None):
    """Warm one upstream connection for the next lesson request.

    Returns a short status string; never raises. Off by default
    (HONEYCOMB_WARM_CONNECTION=1 enables). Skipped in offline mode, when a
    test client override is active, or when no upstream is configured.
    """
    if not _warm_connection_enabled():
        return "disabled"
    if _offline_mode():
        return "offline"
    if _CANVAS_CLIENT_OVERRIDE is not None:
        return "override"
    if not getattr(inference, "HOST", "") or not getattr(inference, "PATH", ""):
        return "unconfigured"
    try:
        if nexus is None:
            nexus = _get_nexus()
    except Exception:
        return "unavailable"
    if nexus is None:
        return "unavailable"
    return _CONNECTION_WARMER.warm(nexus)


def _get_decision():
    """Lazily import decision.py if present on disk."""
    global _DECISION_MOD
    with _DECISION_LOCK:
        if _DECISION_MOD is not None:
            return _DECISION_MOD
        if not (BASE_DIR / "decision.py").is_file():
            return None
        try:
            _DECISION_MOD = importlib.import_module("decision")
        except Exception:
            _DECISION_MOD = None
        return _DECISION_MOD


def _get_swarm():
    """Lazily import swarm_engine.py if present on disk."""
    global _SWARM_MOD
    with _SWARM_LOCK:
        if _SWARM_MOD is not None:
            return _SWARM_MOD
        if not (BASE_DIR / "swarm_engine.py").is_file():
            return None
        try:
            _SWARM_MOD = importlib.import_module("swarm_engine")
        except Exception:
            _SWARM_MOD = None
        return _SWARM_MOD


_LESSON_STREAM_MOD = None
_LESSON_STREAM_LOCK = threading.Lock()


def _get_lesson_stream():
    """Lazily import lesson_stream.py — the single-call Canvas v2 pipeline.

    Lessons are one streaming Nexus Auto request, not a swarm; the legacy
    parallel multi-agent pipelines stay in swarm_engine.py.
    """
    global _LESSON_STREAM_MOD
    with _LESSON_STREAM_LOCK:
        if _LESSON_STREAM_MOD is None:
            if not (BASE_DIR / "lesson_stream.py").is_file():
                return None
            try:
                _LESSON_STREAM_MOD = importlib.import_module("lesson_stream")
            except Exception:
                _LESSON_STREAM_MOD = None
        return _LESSON_STREAM_MOD


def _strip_xml_decl(svg_data):
    """Return inline <svg...> string with any <?xml ...?> declaration removed."""
    if not svg_data:
        return ""
    if isinstance(svg_data, (bytes, bytearray)):
        s = svg_data.decode("utf-8", "replace").strip()
    else:
        s = str(svg_data).strip()
    if s.startswith("<?xml"):
        idx = s.find("?>")
        if idx != -1:
            s = s[idx + 2:].strip()
    return s


def _compile_svg(kind, term, items, meta=None, uncached=False):
    """Compile SVG via render.py and return (svg_inline_str, elapsed_us, full_svg_str)."""
    safe_kind = kind if kind in KINDS else "FLOW"
    fn = render.svg_for_uncached if uncached else render.svg_for
    t0 = time.perf_counter_ns()
    raw_bytes = fn(safe_kind, term or "Diagram", items, meta=meta)
    t1 = time.perf_counter_ns()
    full_str = (
        raw_bytes.decode("utf-8", "replace")
        if isinstance(raw_bytes, (bytes, bytearray))
        else str(raw_bytes)
    )
    return _strip_xml_decl(full_str), round((t1 - t0) / 1000.0, 2), full_str


def _diagram_reason(plan, term, kind=None):
    """Short human rationale for why this diagram exists (planner why_here, else derived)."""
    why = plan.get("why_here") if isinstance(plan, dict) else ""
    if isinstance(why, str) and why.strip():
        return _clip_str(why.strip(), 80)
    k = str(kind or (plan.get("kind") if isinstance(plan, dict) else "") or "FLOW").upper()
    t = str(term or "this idea").strip() or "this idea"
    templates = {
        "MECHANISM": "Shows how {t} works as a mechanism",
        "STATES": "Compares the stages of {t} side by side",
        "CYCLE": "Traces the repeating loop behind {t}",
        "FLOW": "Follows {t} step by step",
        "COMPARE": "Weighs the two sides of {t}",
        "BRANCH": "Maps the decision path in {t}",
        "PARTS": "Breaks {t} into its parts",
        "WAVE": "Visualizes the wave behavior of {t}",
        "CIRCUIT": "Traces the electrical path in {t}",
        "STACK": "Stacks the layers of {t}",
        "CURVE": "Plots the curve and shaded area behind {t}",
    }
    return _clip_str(templates.get(k, "Visual summary of {t}").format(t=t), 80)


def _normalize_diagram(diag):
    """Ensure a diagram dict has svg_inline (str), svg_us, why_here and hero_step."""
    if not isinstance(diag, dict):
        return diag
    raw_svg = diag.get("svg")
    if isinstance(raw_svg, (bytes, bytearray)):
        raw_svg = raw_svg.decode("utf-8", "replace")
        diag["svg"] = raw_svg
    if raw_svg and not diag.get("svg_inline"):
        diag["svg_inline"] = _strip_xml_decl(raw_svg)
    elif diag.get("svg_inline") and not raw_svg:
        diag["svg_inline"] = _strip_xml_decl(diag["svg_inline"])
    diag.setdefault("svg_us", 0.0)
    meta = diag.get("meta")
    if isinstance(meta, dict):
        diag.setdefault("why_here", meta.get("why_here", ""))
        diag.setdefault("hero_step", meta.get("hero_step", 0))
    else:
        diag.setdefault("why_here", "")
        diag.setdefault("hero_step", 0)
    if not diag.get("why_here"):
        diag["why_here"] = ""
    hs = diag.get("hero_step")
    items = diag.get("items")
    if isinstance(hs, bool) or not isinstance(hs, int) or hs < 0:
        diag["hero_step"] = 0
    elif isinstance(items, list) and items and hs >= len(items):
        diag["hero_step"] = len(items) - 1
    return diag


def _fireworks_headers(api_key, accept="application/json"):
    return {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": accept,
    }


def _fireworks_post(payload, api_key, timeout=60):
    guard = _provider_guard()
    conn = http.client.HTTPSConnection(inference.HOST, context=_ssl_context(), timeout=timeout)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    rec = None
    try:
        rec = guard.before_send()
        try:
            conn.request("POST", inference.PATH, body=inference.chat_body(body), headers=_fireworks_headers(api_key))
            resp = conn.getresponse()
            raw = resp.read().decode("utf-8", "replace")
            status = resp.status
        except Exception as exc:
            guard.after_error(rec, exc)
            raise
    finally:
        conn.close()
    guard.after_response(rec, status, raw)
    if status != 200:
        raise RuntimeError(f"Fireworks HTTP {status}: {raw[:300]}")
    return json.loads(raw)


def _fireworks_stream(payload, api_key, timeout=90):
    guard = _provider_guard()
    conn = http.client.HTTPSConnection(inference.HOST, context=_ssl_context(), timeout=timeout)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    rec = None
    try:
        rec = guard.before_send()
        try:
            conn.request(
                "POST",
                inference.PATH,
                body=inference.chat_body(body),
                headers=_fireworks_headers(api_key, accept="text/event-stream"),
            )
            resp = conn.getresponse()
        except Exception as exc:
            guard.after_error(rec, exc)
            raise
    except Exception:
        conn.close()
        raise
    if resp.status != 200:
        raw = resp.read().decode("utf-8", "replace")
        guard.after_response(rec, resp.status, raw)
        conn.close()
        raise RuntimeError(f"Fireworks HTTP {resp.status}: {raw[:300]}")
    guard.after_response(rec, resp.status)
    return conn, _GuardedStreamResponse(resp, guard, rec)


_ORIG_FIREWORKS_STREAM = _fireworks_stream


class _GuardedStreamResponse:
    """Proxy for a streamed provider response: records stream_finished_at in
    the attempt ledger when the consumer reaches end-of-stream (or closes)."""

    def __init__(self, resp, guard, record):
        self._resp = resp
        self._guard = guard
        self._record = record
        self._ended = False

    def _end(self):
        if not self._ended:
            self._ended = True
            self._guard.after_stream_end(self._record)

    def read(self, *args, **kwargs):
        data = self._resp.read(*args, **kwargs)
        if not data:
            self._end()
        return data

    def readline(self, *args, **kwargs):
        data = self._resp.readline(*args, **kwargs)
        if not data:
            self._end()
        return data

    def close(self):
        self._end()
        return self._resp.close()

    def __getattr__(self, name):
        return getattr(self._resp, name)


def _guess_term(text):
    """Extract a short concept title from a paragraph when no explicit term is given."""
    clean = " ".join(str(text).split())
    if not clean:
        return "Concept"
    first_sent = re.split(r"(?<=[.!?])\s+", clean, maxsplit=1)[0]
    words = first_sent.split()
    return " ".join(words[:5]).rstrip(".,;:")


def _fallback_analyze_page(paragraphs, margin_px, max_slots):
    """Clean fallback when decision.py is not yet present."""
    t0 = time.perf_counter()
    cues = (
        "heat", "pump", "refrigerant", "coil", "valve", "motor", "impeller", "blade",
        "induction", "magnetic", "eddy", "torpor", "hibernat", "heart", "metabolism",
        "tidal", "gravity", "orbit", "wave", "phase", "interference", "attention",
        "softmax", "mask", "token", "simpson", "paradox", "cycle", "stage", "vs",
    )
    scored = []
    for idx, p in enumerate(paragraphs):
        if not isinstance(p, dict):
            continue
        raw_text = str(p.get("text") or "")
        text = raw_text.strip() if isinstance(p.get("table"), dict) else " ".join(raw_text.split())
        if len(text) < 40 and not isinstance(p.get("table"), dict):
            continue
        low = text.lower()
        hits = sum(1 for c in cues if c in low)
        has_num = 1.0 if re.search(r"\d", text) else 0.0
        vp_bonus = 0.15 if p.get("in_viewport") else 0.0
        score = min(1.0, 0.25 + hits * 0.12 + has_num * 0.12 + vp_bonus)
        scored.append((score, idx, p, text))
    scored.sort(key=lambda r: (-r[0], r[1]))

    spacing = 260.0 if margin_px >= 280 else 0.0
    placement = "margin" if margin_px >= 280 else "inline-pill"
    chosen = []
    used_tops = []
    for score, idx, p, text in scored:
        if len(chosen) >= max_slots:
            break
        top = float(p.get("top") or (idx * 180))
        if spacing and any(abs(top - t) < spacing for t in used_tops):
            continue
        chosen.append((score, idx, p, text, top))
        used_tops.append(top)
    chosen.sort(key=lambda r: r[4])

    client = _get_nexus()
    diagrams = []
    skipped = []
    svg_total_us = 0.0
    prompt_tokens = 0
    completion_tokens = 0
    model_used = "auto"

    def _run_one(entry):
        score, idx, p, text, top = entry
        term = _guess_term(text)
        plan = client.plan_topic(term, text[:4000 if isinstance(p.get("table"), dict) else 1200])
        svg_inline, svg_us, full_svg = _compile_svg(
            plan["kind"], term, plan["items"], meta=plan.get("meta")
        )
        diagram = {
            "paragraph_id": p.get("id", f"p-{idx}"),
            "term": term,
            "anchor_phrase": term,
            "reason": _diagram_reason(plan, term, plan["kind"]),
            "top": top,
            "placement": placement,
            "score": round(score, 3),
            "kind": plan["kind"],
            "theme": plan["theme"],
            "subtitle": plan["subtitle"],
            "why_here": plan.get("why_here", ""),
            "hero_step": plan.get("hero_step", 0),
            "items": plan["items"],
            "modes": plan.get("modes") or [],
            "gauges": plan.get("gauges") or [],
            "meta": plan.get("meta") or {},
            "svg": full_svg,
            "svg_inline": svg_inline,
            "svg_us": svg_us,
            "model": plan.get("model", "auto"),
            "prompt_tokens": plan.get("prompt_tokens", 0),
            "completion_tokens": plan.get("completion_tokens", 0),
        }
        if isinstance(p.get("table"), dict):
            diagram["table"] = p["table"]
        return diagram

    if chosen:
        with ThreadPoolExecutor(max_workers=min(4, len(chosen))) as ex:
            futs = {ex.submit(_run_one, c): c for c in chosen}
            for fut in as_completed(futs):
                c = futs[fut]
                try:
                    d = fut.result()
                    svg_total_us += d.get("svg_us", 0.0)
                    prompt_tokens += d.get("prompt_tokens", 0)
                    completion_tokens += d.get("completion_tokens", 0)
                    if d.get("model"):
                        model_used = d["model"]
                    diagrams.append(d)
                except Exception as exc:
                    skipped.append({
                        "paragraph_id": c[2].get("id"),
                        "reason": f"{type(exc).__name__}: {exc}",
                    })

    diagrams.sort(key=lambda d: float(d.get("top") or 0))
    slots = [
        {
            "paragraph_id": d["paragraph_id"],
            "top": d["top"],
            "placement": d["placement"],
            "score": d["score"],
        }
        for d in diagrams
    ]
    return {
        "slots": slots,
        "diagrams": diagrams,
        "skipped": skipped,
        "stats": {
            "stage1_ms": 0.5,
            "stage2_select_s": 0.0,
            "stage2_gen_s": round(time.perf_counter() - t0, 3),
            "wall_s": round(time.perf_counter() - t0, 3),
            "svg_total_us": round(svg_total_us, 2),
            "model": model_used,
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "fallback": True,
        },
    }


def _fallback_voice_resolve(transcript, active_paragraph, existing_diagrams):
    """Fast local voice command parser + live Nexus fallback for open questions."""
    t0 = time.perf_counter()
    low = transcript.lower().strip()
    active_id = (active_paragraph or {}).get("id")
    first_diag_id = None
    for d in (existing_diagrams or []):
        if isinstance(d, dict):
            if active_id and d.get("paragraph_id") == active_id:
                first_diag_id = d.get("id") or d.get("paragraph_id")
                break
            if first_diag_id is None:
                first_diag_id = d.get("id") or d.get("paragraph_id")

    def _ctrl(command, value=None):
        return {
            "action": "control",
            "command": command,
            "value": value,
            "target_id": first_diag_id or active_id,
            "latency_ms": round((time.perf_counter() - t0) * 1000.0, 2),
        }

    if re.search(r"\bnext\b", low):
        return _ctrl("next")
    if re.search(r"\b(prev|previous|back)\b", low):
        return _ctrl("prev")
    m = re.search(r"\bstep\s*([1-4])\b", low)
    if m:
        return _ctrl("step", int(m.group(1)))
    if "cooling" in low or "flip to cool" in low:
        return _ctrl("cooling")
    if "heating" in low or "flip to heat" in low:
        return _ctrl("heating")
    if re.search(r"\b(run|spin|start)\b.*\bmotor\b|\bmotor\s+on\b|\bspin\b", low):
        return _ctrl("run_motor")
    if re.search(r"\bstop\b.*\bmotor\b|\bcutaway\b|\bmotor\s+off\b", low):
        return _ctrl("stop_motor")
    if re.search(r"\bplay\b|\bstep through\b", low):
        return _ctrl("play")
    if re.search(r"\bpause\b|\bstop\b", low):
        return _ctrl("pause")
    m = re.search(r"\bphase\s*(\d{1,3})\b", low)
    if m:
        return _ctrl("phase", max(0, min(180, int(m.group(1)))))
    if "deep torpor" in low or "torpor" in low:
        return _ctrl("deep_torpor")
    if "arousal" in low or "wake" in low:
        return _ctrl("arousal")

    # Open-ended spoken question -> live Fireworks Nexus diagram grounded in active paragraph
    excerpt = str((active_paragraph or {}).get("text") or "").strip()
    if not excerpt:
        for d in (existing_diagrams or []):
            if isinstance(d, dict) and d.get("subtitle"):
                excerpt = str(d["subtitle"])
                break
    excerpt = (excerpt + f"\n\nReader question: {transcript}").strip()
    term = transcript.rstrip("?!. ")[:64] or "Voice Question"
    client = _get_nexus()
    plan = client.plan_topic(term, excerpt[:1400])
    svg_inline, svg_us, full_svg = _compile_svg(
        plan["kind"], term, plan["items"], meta=plan.get("meta")
    )
    return {
        "action": "spawn_diagram",
        "paragraph_id": active_id or "p-0",
        "diagram": {
            "paragraph_id": active_id or "p-0",
            "term": term,
            "reason": _diagram_reason(plan, term, plan["kind"]),
            "kind": plan["kind"],
            "theme": plan["theme"],
            "subtitle": plan["subtitle"],
            "why_here": plan.get("why_here", ""),
            "hero_step": plan.get("hero_step", 0),
            "items": plan["items"],
            "modes": plan.get("modes") or [],
            "gauges": plan.get("gauges") or [],
            "meta": plan.get("meta") or {},
            "svg": full_svg,
            "svg_inline": svg_inline,
            "svg_us": svg_us,
        },
        "latency_s": round(time.perf_counter() - t0, 3),
        "model": plan.get("model", "auto"),
    }


def _extract_partial_hero_step(buf, max_step=3):
    """Best-effort extraction of an integer hero_step from a partial JSON buffer."""
    m = re.search(r'"hero_step"\s*:\s*(-?\d+)', buf)
    if not m:
        return 0
    try:
        v = int(m.group(1))
    except ValueError:
        return 0
    return max(0, min(max_step, v))


def _extract_complete_json_string(buf, key):
    """Extract a completed JSON string field `"key": "..."` from a partial JSON stream."""
    m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)"' % re.escape(key), buf)
    if not m:
        return None
    try:
        return json.loads('"' + m.group(1) + '"')
    except Exception:
        return m.group(1)


def _extract_completed_items(buf):
    """Scan `"items": [...]` in a partial JSON buffer and return all closed item dicts."""
    m = re.search(r'"items"\s*:\s*\[', buf)
    if not m:
        return []
    i = m.end()
    n = len(buf)
    depth = 0
    in_str = False
    esc = False
    obj_start = None
    found = []
    while i < n:
        c = buf[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        else:
            if c == '"':
                in_str = True
            elif c == "{":
                if depth == 0:
                    obj_start = i
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0 and obj_start is not None:
                    frag = buf[obj_start:i + 1]
                    try:
                        obj = json.loads(frag)
                        if isinstance(obj, dict) and obj.get("label"):
                            found.append(obj)
                    except Exception:
                        pass
                    obj_start = None
            elif c == "]" and depth == 0:
                break
        i += 1
    return found


class _BodyError(Exception):
    """Request body cannot be read safely; respond with `code` and close."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "HoneycombMarginalia/1.0"
    timeout = SOCKET_TIMEOUT_S

    def log_message(self, fmt, *args):
        sys.stderr.write("[honeycomb] " + (fmt % args) + "\n")

    # ---------------- access control ----------------

    def _server_port(self):
        return getattr(self.server, "allowed_port", None)

    def _route_path(self):
        return self.path.split("?", 1)[0]

    def _origin_ok(self, path=None):
        origins = self.headers.get_all("Origin", [])
        if len(origins) > 1:
            return False
        if not origins:
            # Native clients (URLSession, curl, the extension service worker on
            # some Chrome builds) send no Origin; browsers always send one on
            # cross-origin and POST requests, so web pages cannot get here.
            return True
        origin = origins[0]
        path = path or self._route_path()
        screen = path in SCREEN_ENDPOINTS
        ext_origin = getattr(self.server, "extension_origin", None)
        if ext_origin and origin.startswith("chrome-extension://"):
            return origin == ext_origin and not screen
        return _is_trusted_origin(origin, self._server_port(), screen=screen)

    def _reject(self, code, message):
        self.close_connection = True
        self._json(code, {"error": message}, close=True)
        return False

    def _guard(self, check_origin, *, post=False):
        """Reject DNS-rebinding hosts, untrusted origins, and unpaired extension POSTs."""
        hosts = self.headers.get_all("Host", [])
        extra = getattr(self.server, "extra_hosts", ())
        if len(hosts) > 1 or not _is_allowed_host_header(hosts[0] if hosts else None, extra):
            return self._reject(403, "Host not allowed")
        if check_origin:
            origins = self.headers.get_all("Origin", [])
            if len(origins) > 1 or (origins and not self._origin_ok()):
                return self._reject(403, "Origin not allowed")
            token = getattr(self.server, "extension_token", None)
            if post and token:
                self_origin = f"http://{hosts[0].lower()}" if hosts else None
                if origins != [self_origin]:
                    auth = self.headers.get_all("Authorization", [])
                    if (len(auth) != 1
                            or not hmac.compare_digest(
                                auth[0].encode(), f"Bearer {token}".encode()
                            )):
                        return self._reject(403, "Extension pairing token required")
        return True

    def _cors(self):
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        extra = getattr(self.server, "extra_hosts", ())
        host_ok = len(hosts) <= 1 and _is_allowed_host_header(hosts[0] if hosts else None, extra)
        if host_ok and len(origins) == 1 and self._origin_ok():
            self.send_header("Access-Control-Allow-Origin", origins[0])
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
            self.send_header("Access-Control-Max-Age", "600")
        # Untrusted / missing origins get no Access-Control-Allow-* headers.
        self.send_header("Vary", "Origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=(), close=False):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self._cors()
        header_names = {name.lower() for name, _ in headers}
        for name, value in headers:
            self.send_header(name, value)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        if ctype.startswith("text/html"):
            self.send_header("X-Frame-Options", "DENY")
            if "content-security-policy" not in header_names:
                self.send_header("Content-Security-Policy", "frame-ancestors 'none'")
        else:
            # API responses may carry screenshots / OCR text: never cache.
            self.send_header("Cache-Control", "no-store")
        if close or self.close_connection:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True

    def _json(self, code, obj, close=False):
        self._send(code, json.dumps(obj, ensure_ascii=False), close=close)

    def _read_json(self):
        """Read and parse the JSON request body safely."""
        if self.headers.get_all("Transfer-Encoding"):
            self._reject(411, "chunked request bodies are not supported; send Content-Length")
            return None
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) > 1:
            self._reject(400, "Expected one valid Content-Length")
            return None
        raw_len = lengths[0].strip() if lengths else ""
        if not raw_len:
            digits = ""
            length = 0
        else:
            if not re.fullmatch(r"[0-9]+", raw_len):
                self._reject(400, "Expected one valid Content-Length")
                return None
            digits = raw_len.lstrip("0")
            length = int(digits or "0")
        types = self.headers.get_all("Content-Type", [])
        if types or length > 0:
            if len(types) != 1 or self.headers.get_content_type() != "application/json":
                self._reject(415, "Expected application/json")
                return None
        max_bytes = (
            MAX_BODY_BYTES
            if self._route_path() in SCREEN_ENDPOINTS
            else min(MAX_BODY_BYTES, MAX_JSON_BODY_BYTES)
        )
        if len(digits) > 9 or length > max_bytes:
            self._reject(413, f"Request body too large (max {max_bytes} bytes)")
            return None
        if length == 0:
            return {}
        try:
            raw = self.rfile.read(length)
        except TimeoutError:
            self._reject(408, "Request body timed out")
            return None
        if len(raw) != length:
            self._reject(400, "incomplete request body")
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValueError("expected a JSON object")
            return data
        except (ValueError, RecursionError):
            self._reject(400, "Invalid JSON body")
            return None

    def do_OPTIONS(self):
        if not self._guard(check_origin=True):
            return
        self._send(204, b"", close=True)

    def _serve_html(self, filename):
        p = BASE_DIR / filename
        if not p.is_file():
            self._json(404, {"error": f"{filename} not found"})
            return
        body = p.read_bytes()
        headers = ()
        if filename == "reader.html":
            nonce = secrets.token_urlsafe(24)
            body = body.replace(b"<script>", f'<script nonce="{nonce}">'.encode())
            headers = (("Content-Security-Policy",
                        "default-src 'none'; "
                        f"script-src 'self' 'nonce-{nonce}'; "
                        "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; "
                        "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"),)
        self._send(200, body, "text/html; charset=utf-8", headers)

    def _serve_static(self, filename, ctype):
        p = BASE_DIR / filename
        if not p.is_file():
            self._json(404, {"error": f"{filename} not found"})
            return
        self._send(200, p.read_bytes(), ctype)

    def do_GET(self):
        if not self._guard(check_origin=False):
            return
        if (self.headers.get_all("Transfer-Encoding")
                or self.headers.get_all("Content-Length", []) not in ([], ["0"])):
            self._reject(400, "Unexpected request body")
            return
        path = self._route_path()
        if path == "/":
            self._serve_html("reader.html")
        elif path == "/ask":
            self._serve_html("reader.html")
        elif path == "/ask.js":
            self._serve_static("ask.js", "application/javascript; charset=utf-8")
        elif path == "/ask.css":
            self._serve_static("ask.css", "text/css; charset=utf-8")
        elif path == "/lens_dock.js":
            self._serve_static("lens_dock.js", "application/javascript; charset=utf-8")
        elif path == "/lens_dock.css":
            self._serve_static("lens_dock.css", "text/css; charset=utf-8")
        elif path == "/canvas_contract.js":
            self._serve_static("canvas_contract.js", "application/javascript; charset=utf-8")
        elif path == "/canvas_layout.js":
            self._serve_static("canvas_layout.js", "application/javascript; charset=utf-8")
        elif path == "/canvas_runtime.js":
            self._serve_static("canvas_runtime.js", "application/javascript; charset=utf-8")
        elif path == "/canvas.css":
            self._serve_static("canvas.css", "text/css; charset=utf-8")
        elif path == "/lesson_contract.js":
            self._serve_static("lesson_contract.js", "application/javascript; charset=utf-8")
        elif path == "/lesson_runtime.js":
            self._serve_static("lesson_runtime.js", "application/javascript; charset=utf-8")
        elif path == "/lesson.css":
            self._serve_static("lesson.css", "text/css; charset=utf-8")
        elif path == "/gallery":
            self._serve_html("gallery.html")
        elif path == "/overlay":
            self._serve_html("overlay.html")
        elif path == "/screen":
            self._serve_html("screen.html")
        elif path == "/diagram-controls.js":
            self._send(
                200,
                (BASE_DIR / "extension" / "diagram-controls.js").read_bytes(),
                "text/javascript; charset=utf-8",
            )
        elif path == "/table_utils.js":
            self._send(
                200,
                (BASE_DIR / "extension" / "table_utils.js").read_bytes(),
                "text/javascript; charset=utf-8",
            )
        elif path == "/api/health":
            if _NEXUS_CLIENT is not None and getattr(_NEXUS_CLIENT, "model", None):
                health_model = _NEXUS_CLIENT.model
                degraded = None
            elif "MODAL_LLM_BASE_URL" in os.environ or "MODAL_LLM_MODEL" in os.environ:
                try:
                    _, health_model, _ = nexus_transport._modal_config()
                except ValueError as exc:
                    health_model = None
                    degraded = str(exc)
                else:
                    degraded = None
            else:
                health_model = inference.MODEL
                degraded = None
            health = {
                "ok": True,
                "model": health_model,
                "provider": (
                    "modal"
                    if ("MODAL_LLM_BASE_URL" in os.environ or "MODAL_LLM_MODEL" in os.environ)
                    else inference.PROVIDER
                ),
                "degraded": degraded,
                "lesson_model": _lesson_model(),
                "open_weights": True,
                "has_decision": _get_decision() is not None,
                "swarm_ready": _get_swarm() is not None,
                "provider_attempts": _provider_guard().events(),
                "instance_id": _INSTANCE_ID,
                "endpoints": [
                    "/",
                    "/ask",
                    "/gallery",
                    "/overlay",
                    "/screen",
                    "/api/health",
                    "/api/analyze-page",
                    "/api/stream-explain",
                    "/api/voice",
                    "/api/ask",
                    "/api/race",
                    "/api/screen-snapshot",
                    "/api/capture-local-screen",
                    "/api/explain-screen",
                    "/api/explain-region",
                    "/api/swarm-screen",
                    "/api/swarm-region",
                    "/api/swarm-deepen",
                    "/api/swarm-autopilot",
                    "/api/context/clear",
                    "/api/lesson/warm",
                    "/api/lesson/illustration",
                ],
            }
            try:
                from crop_classifier.inference import status as crop_classifier_status
                health["crop_classifier"] = crop_classifier_status()
            except Exception as exc:
                health["crop_classifier"] = {"available": False, "error": str(exc)[:120]}
            try:
                from table_structure.inference import status as table_structure_status
                health["table_structure"] = table_structure_status()
            except Exception as exc:
                health["table_structure"] = {"available": False, "error": str(exc)[:120]}
            # Rollout switches are advertised only when enabled so old clients
            # and the default experience stay unchanged.
            if _flag_enabled("HONEYCOMB_SIMPLE_DOCK"):
                health["simple_dock"] = True
            if _canvas_flag_on():
                health["canvas_v1"] = True
            if _canvas_v2_flag_on():
                health["canvas_v2"] = True
                # Expression vocabulary the v2 contract accepts (sin/cos/sqrt,
                # constant pi). Advertised so a client can compare before use;
                # within this deployment client and server are co-served, so
                # this is a capability surface, not yet a negotiation.
                try:
                    lesson_contract_mod = _get_lesson_modules()["contract"]
                    health["lesson_expr_funcs"] = list(lesson_contract_mod.EXPR_FUNCS)
                    health["lesson_expr_consts"] = list(lesson_contract_mod.EXPR_CONSTS)
                    health["lesson_elements"] = list(lesson_contract_mod.ELEMENT_KINDS)
                except Exception:
                    pass
                image_gen_mod = _get_image_gen()
                try:
                    img_configured = bool(
                        image_gen_mod is not None and image_gen_mod.is_configured()
                    )
                    img_provider = (
                        image_gen_mod.provider_name()
                        if image_gen_mod is not None
                        else "none"
                    )
                except Exception:
                    img_configured = False
                    img_provider = "none"
                health["lesson_image_gen"] = bool(img_configured and not _offline_mode())
                health["lesson_image_provider"] = img_provider
            if _quick_explain_flag_on():
                health["quick_explain"] = True
                if _quick_writer_mode() == "brief":
                    health["quick_writer"] = "brief"
                    if _adaptive_thinking_enabled():
                        health["adaptive_thinking"] = True
                        with _ROUTE_LOCK:
                            health["thinking_routes"] = dict(_ROUTE_COUNTS)
                        if _jev_enabled():
                            health["jev_thinking"] = True
                            health["jev_local_first"] = True
            if _offline_mode():
                health["offline"] = True
            if _warm_connection_enabled():
                health["warm_connection"] = True
            self._json(200, health)
        else:
            self._json(404, {"error": "not found", "path": path})

    def do_POST(self):
        if not self._guard(check_origin=True, post=True):
            return
        path = self._route_path()
        routes = {
            "/api/analyze-page": self._h_analyze_page,
            "/api/stream-explain": self._h_stream_explain,
            "/api/voice": self._h_voice,
            "/api/ask": self._h_ask,
            "/api/race": self._h_race,
            "/api/screen-snapshot": self._h_screen_snapshot,
            "/api/capture-local-screen": self._h_capture_local_screen,
            # Canonical names for the Lens explain paths (single Nexus stream
            # with canvas v2, or the legacy multi-agent pipeline otherwise).
            "/api/explain-screen": self._h_swarm_screen,
            "/api/explain-region": self._h_swarm_region,
            # Legacy aliases kept so older clients keep working.
            "/api/swarm-screen": self._h_swarm_screen,
            "/api/swarm-region": self._h_swarm_region,
            # These two genuinely fan out to parallel agents: swarm applies.
            "/api/swarm-deepen": self._h_swarm_deepen,
            "/api/swarm-autopilot": self._h_swarm_autopilot,
            "/api/context/clear": self._h_context_clear,
            "/api/lesson/warm": self._h_lesson_warm,
            "/api/lesson/illustration": self._h_lesson_illustration,
        }
        fn = routes.get(path)
        if fn is None:
            # Body is not consumed: close so it can't be parsed as a new request.
            self._reject(404, "Not found")
            return
        payload = self._read_json()
        if payload is None:
            return
        self._response_started = False
        try:
            fn(payload)
        except ConnectionError:
            self.close_connection = True
        except Exception:
            traceback.print_exc()
            if getattr(self, "_response_started", False):
                # Headers already sent (SSE): can't send a second status line.
                self.close_connection = True
                return
            try:
                self._json(500, {"error": "Request failed"})
            except Exception:
                self.close_connection = True

    # ---------------- Offline-mode guards ----------------

    def _offline_blocked_json(self):
        """Return True (after sending a 503 JSON error) when offline mode is on."""
        if not _offline_mode():
            return False
        self._json(503, {
            "error": "offline mode is enabled (HONEYCOMB_CANVAS_OFFLINE=1); live model calls are disabled",
            "code": "OFFLINE_MODE",
        })
        return True

    def _offline_sse_error(self):
        """Emit an explicit offline error event and close the SSE stream."""
        emit, finish = self._begin_sse()
        try:
            emit("error", {
                "error": "offline mode is enabled (HONEYCOMB_CANVAS_OFFLINE=1); live model calls are disabled",
                "code": "OFFLINE_MODE",
            })
        finally:
            finish()

    # ---------------- POST /api/analyze-page ----------------

    def _h_analyze_page(self, payload):
        if self._offline_blocked_json():
            return
        raw_paragraphs = payload.get("paragraphs", [])
        margin_px = payload.get("margin_px", 360)
        max_slots = payload.get("max_slots", 4)
        if (type(margin_px) not in (int, float) or not 0 <= margin_px <= 100_000
                or type(max_slots) is not int or not 1 <= max_slots <= 8
                or not isinstance(raw_paragraphs, list)
                or not all(_valid_paragraph(p) for p in raw_paragraphs)):
            self._json(400, {"error": "Invalid paragraph list, margin_px or max_slots"})
            return
        paragraphs = []
        for p in raw_paragraphs[:800]:
            p = dict(p)
            p["text"] = _clip_str(p.get("text"), 4000)
            if "table" in p:
                p["table"] = _sanitize_table(p["table"])
            paragraphs.append(p)
        dec = _get_decision()
        if dec is not None and hasattr(dec, "analyze_article"):
            result = dec.analyze_article(
                paragraphs,
                margin_px=margin_px,
                max_slots=max_slots,
                nexus=_get_nexus(),
            )
            if isinstance(result, dict):
                for d in result.get("diagrams") or []:
                    _normalize_diagram(d)
            self._json(200, result)
            return
        result = _fallback_analyze_page(paragraphs, margin_px, max_slots)
        for diagram in result["diagrams"]:
            _normalize_diagram(diagram)
        self._json(200, result)

    # ---------------- POST /api/stream-explain ----------------

    def _h_stream_explain(self, payload):
        if _offline_mode():
            self._offline_sse_error()
            return
        term = payload.get("term", "")
        excerpt = payload.get("excerpt", "")
        if not isinstance(term, str) or not isinstance(excerpt, str):
            self._json(400, {"error": "Expected text term and excerpt"})
            return
        term = _clip_str(term, 200).strip() or "Concept"
        excerpt = _clip_str(excerpt, 4000).strip()
        table = payload.get("table")
        if table is not None and not _valid_table(table):
            self._json(400, {"error": "Invalid table payload"})
            return
        if table is not None:
            table = _sanitize_table(table)
        use_legacy_stream = _fireworks_stream is not _ORIG_FIREWORKS_STREAM
        nexus = None if use_legacy_stream else _get_nexus()
        model_requested = inference.MODEL if use_legacy_stream else nexus.model

        req = {
            "stream": True,
            "temperature": 0,
            "max_tokens": 560,
            "response_format": RESPONSE_FORMAT,
            "stream_options": {"include_usage": True},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"term": term, "excerpt": excerpt[:4000], **({"table": table} if table is not None else {})},
                        ensure_ascii=False,
                    ),
                },
            ],
        }

        emit, finish = self._begin_sse()
        t0 = time.perf_counter()

        def elapsed_ms():
            return round((time.perf_counter() - t0) * 1000.0, 1)

        def compile_partial(kind, theme, subtitle, items, why_here="", hero_step=0):
            safe_kind = kind if kind in KINDS else "FLOW"
            safe_theme = theme if theme in THEMES else "general"
            padded = []
            for it in items:
                padded.append({
                    "label": str(it.get("label") or "Stage"),
                    "body": str(it.get("body") or "Streaming detail…"),
                    "icon": str(it.get("icon") or "spark"),
                    "stat": str(it.get("stat") or ""),
                })
            minimum, maximum = ITEM_COUNTS[safe_kind]
            while len(padded) < minimum:
                padded.append({
                    "label": f"Stage {len(padded) + 1}",
                    "body": "Assembling detail…",
                    "icon": "spark",
                    "stat": "…",
                })
            meta = {
                "theme": safe_theme,
                "subtitle": subtitle or term,
                "why_here": why_here or "",
                "hero_step": hero_step if isinstance(hero_step, int) and 0 <= hero_step <= 3 else 0,
                "icons": [it["icon"] for it in padded],
                "stats": [it["stat"] for it in padded],
                "modes": [],
                "gauges": [],
            }
            try:
                inline, us, _ = _compile_svg(safe_kind, term, padded[:maximum], meta=meta)
                return inline, us
            except Exception:
                return "", 0.0

        buf = ""
        frame_sent = False
        emitted_items = 0
        usage = {}
        model_used = model_requested

        def _consume_chunk(read_chunk):
            nonlocal buf, frame_sent, emitted_items, usage, model_used
            sse_buf = ""
            decoder = codecs.getincrementaldecoder("utf-8")("replace")
            while True:
                raw_chunk = read_chunk(4096)
                sse_buf += decoder.decode(raw_chunk, final=not raw_chunk)
                if not raw_chunk and sse_buf:
                    sse_buf += "\n"
                while "\n" in sse_buf:
                    line, sse_buf = sse_buf.split("\n", 1)
                    line = line.strip()
                    if not line.startswith("data:"):
                        continue
                    data_str = line[5:].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        ev = json.loads(data_str)
                    except Exception:
                        continue
                    if ev.get("model"):
                        model_used = ev["model"]
                    if ev.get("usage"):
                        usage = ev["usage"]
                    choices = ev.get("choices") or []
                    if not choices:
                        continue
                    piece = (choices[0].get("delta") or {}).get("content")
                    if not piece:
                        continue
                    buf += piece

                    if not frame_sent:
                        k = _extract_complete_json_string(buf, "kind")
                        th = _extract_complete_json_string(buf, "theme")
                        sub = _extract_complete_json_string(buf, "subtitle")
                        if k and th and sub is not None:
                            why = _extract_complete_json_string(buf, "why_here") or ""
                            hero = _extract_partial_hero_step(buf)
                            svg_skel, svg_us = compile_partial(k, th, sub, [], why, hero)
                            emit("frame", {
                                "term": term,
                                "kind": k,
                                "theme": th,
                                "subtitle": sub,
                                "why_here": why,
                                "hero_step": hero,
                                "elapsed_ms": elapsed_ms(),
                                "svg": svg_skel,
                                "svg_us": svg_us,
                            })
                            frame_sent = True

                    found_items = _extract_completed_items(buf)
                    if len(found_items) > emitted_items:
                        k = _extract_complete_json_string(buf, "kind") or "FLOW"
                        th = _extract_complete_json_string(buf, "theme") or "general"
                        sub = _extract_complete_json_string(buf, "subtitle") or term
                        why = _extract_complete_json_string(buf, "why_here") or ""
                        hero = _extract_partial_hero_step(buf)
                        for idx in range(emitted_items, len(found_items)):
                            svg_part, svg_us = compile_partial(
                                k, th, sub, found_items[:idx + 1], why, hero
                            )
                            emit("item", {
                                "index": idx,
                                "item": found_items[idx],
                                "items_so_far": idx + 1,
                                "why_here": why,
                                "hero_step": hero,
                                "elapsed_ms": elapsed_ms(),
                                "svg": svg_part,
                                "svg_us": svg_us,
                            })
                        emitted_items = len(found_items)
                if not raw_chunk:
                    break

        try:
            if use_legacy_stream:
                conn, resp = _fireworks_stream(
                    dict(req, model=inference.MODEL), _load_key(), timeout=90
                )
                try:
                    _consume_chunk(resp.read)
                finally:
                    conn.close()
            else:
                with nexus.stream(req) as read_chunk:
                    _consume_chunk(read_chunk)

            parsed = json.loads(buf)
            plan = validate_rich_plan(parsed)
            svg_inline, svg_us, _ = _compile_svg(
                plan["kind"], term, plan["items"], meta=plan.get("meta")
            )
            done_payload = {
                "term": term,
                "reason": _diagram_reason(plan, term, plan["kind"]),
                "kind": plan["kind"],
                "theme": plan["theme"],
                "subtitle": plan["subtitle"],
                "why_here": plan.get("why_here", ""),
                "hero_step": plan.get("hero_step", 0),
                "items": plan["items"],
                "modes": plan["modes"],
                "gauges": plan["gauges"],
                "meta": plan["meta"],
                "svg": svg_inline,
                "svg_us": svg_us,
                "wall_ms": elapsed_ms(),
                "model": model_used,
                "model_requested": model_requested,
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            }
            if table is not None:
                done_payload["table"] = table
            emit("done", done_payload)
        except Exception:
            traceback.print_exc()
            try:
                emit("error", {"error": "Diagram generation failed"})
            except Exception:
                pass
        finally:
            finish()

    # ---------------- POST /api/voice ----------------

    def _h_voice(self, payload):
        if self._offline_blocked_json():
            return
        transcript = payload.get("transcript")
        active_paragraph = payload.get("active_paragraph", {})
        existing_diagrams = payload.get("existing_diagrams", [])
        if (not isinstance(transcript, str) or not transcript.strip()
                or not _valid_paragraph(active_paragraph)
                or not isinstance(existing_diagrams, list)
                or not all(isinstance(d, dict) for d in existing_diagrams)):
            self._json(400, {"error": "Invalid voice payload"})
            return
        active_paragraph = dict(active_paragraph)
        active_paragraph["text"] = _clip_str(active_paragraph.get("text"), 4000)
        if "table" in active_paragraph:
            active_paragraph["table"] = _sanitize_table(active_paragraph["table"])
        dec = _get_decision()
        if dec is not None and hasattr(dec, "voice_resolve"):
            result = dec.voice_resolve(
                transcript, active_paragraph, existing_diagrams=existing_diagrams, get_nexus=_get_nexus
            )
            if isinstance(result, dict) and isinstance(result.get("diagram"), dict):
                _normalize_diagram(result["diagram"])
            self._json(200, result)
            return
        result = _fallback_voice_resolve(transcript, active_paragraph, existing_diagrams)
        self._json(200, result)

    # ---------------- POST /api/ask ----------------

    def _h_ask(self, payload):
        if self._offline_blocked_json():
            return
        question = str(payload.get("question") or "").strip()
        if not question:
            self._json(400, {"error": "empty question"})
            return
        if len(question) > 500:
            question = question[:500]
        payload = dict(payload)
        payload["question"] = question
        try:
            result = resolve_ask(payload, api_key=_load_key())
        except Exception as exc:  # noqa: BLE001
            self._json(200, {
                "request_id": payload.get("request_id", 0),
                "question": question,
                "action": "no_match",
                "source": "local",
                "message": f"Could not resolve that question ({type(exc).__name__}).",
            })
            return
        self._json(200, result)

    # ---------------- POST /api/race ----------------

    def _h_race(self, payload):
        if self._offline_blocked_json():
            return
        term = payload.get("term", "")
        excerpt = payload.get("excerpt", "")
        if not isinstance(term, str) or not isinstance(excerpt, str):
            self._json(400, {"error": "Expected text term and excerpt"})
            return
        term = term.strip() or "Heat pump"
        excerpt = excerpt.strip()
        client = _get_nexus()

        def run_raw():
            t0 = time.perf_counter()
            prompt = (
                "Output ONLY raw standalone SVG XML (no prose, no markdown fences). "
                'Start with <svg xmlns="http://www.w3.org/2000/svg" width="440" height="320" '
                'viewBox="0 0 440 320"> and end with </svg>. '
                f"Illustrate '{term}' accurately based on this excerpt:\n{excerpt[:2500]}"
            )
            resp = client.chat(
                {
                    "temperature": 0,
                    "max_tokens": 1600,
                    "messages": [
                        {"role": "system", "content": "You output raw SVG XML only."},
                        {"role": "user", "content": prompt},
                    ],
                },
            )
            wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            content = ((resp.get("choices") or [{}])[0].get("message") or {}).get("content", "")
            m = re.search(r"<svg\b.*</svg>", content, re.S)
            raw_svg = m.group(0) if m else ""
            violations = lint_svg(raw_svg) if raw_svg else ["xml: no <svg> element found in output"]
            usage = resp.get("usage") or {}
            return {
                "wall_ms": wall_ms,
                "svg": raw_svg,
                "model": resp.get("model") or client.model,
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "tokens": int(usage.get("total_tokens", 0)),
                "violations": violations,
                "violation_count": len(violations),
            }

        def run_honeycomb():
            t0 = time.perf_counter()
            plan = client.plan_topic(term, excerpt[:2500])
            svg_inline, svg_us, full_svg = _compile_svg(
                plan["kind"],
                term,
                plan["items"],
                meta=plan.get("meta"),
                uncached=True,
            )
            wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            violations = lint_svg(full_svg)
            return {
                "wall_ms": wall_ms,
                "svg": svg_inline,
                "svg_us": svg_us,
                "model": plan.get("model") or client.model,
                "prompt_tokens": int(plan.get("prompt_tokens", 0)),
                "completion_tokens": int(plan.get("completion_tokens", 0)),
                "tokens": int(plan.get("total_tokens", 0)),
                "violations": violations,
                "violation_count": len(violations),
                "plan": {
                    "kind": plan["kind"],
                    "theme": plan["theme"],
                    "subtitle": plan["subtitle"],
                    "why_here": plan.get("why_here", ""),
                    "hero_step": plan.get("hero_step", 0),
                    "items": plan["items"],
                    "modes": plan.get("modes") or [],
                    "gauges": plan.get("gauges") or [],
                },
            }

        with ThreadPoolExecutor(max_workers=2) as ex:
            fut_raw = ex.submit(run_raw)
            fut_hc = ex.submit(run_honeycomb)
            raw_res = fut_raw.result()
            hc_res = fut_hc.result()

        speedup = round(raw_res["wall_ms"] / hc_res["wall_ms"], 2) if hc_res["wall_ms"] > 0 else 0.0
        token_ratio = (
            round(raw_res["tokens"] / hc_res["tokens"], 2)
            if raw_res["tokens"] > 0 and hc_res["tokens"] > 0
            else 0.0
        )
        self._json(200, {
            "term": term,
            "raw": raw_res,
            "honeycomb": hc_res,
            "speedup": speedup,
            "token_ratio": token_ratio,
        })

    # ---------------- Swarm & Screen Endpoints ----------------

    def _begin_sse(self):
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        self._response_started = True
        lock = threading.Lock()

        def emit(event, obj):
            data = json.dumps(obj, ensure_ascii=False)
            chunk = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
            with lock:
                try:
                    self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
                    self.wfile.flush()
                    return True
                except (BrokenPipeError, ConnectionResetError, OSError):
                    return False

        def finish():
            with lock:
                try:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass

        return emit, finish

    def _h_screen_snapshot(self, payload):
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        img_b64 = str(payload.get("image_b64") or "").strip()
        if not img_b64:
            self._json(400, {"error": "missing image_b64"})
            return
        mime = _safe_mime(payload.get("mime"))
        width = _safe_int(payload.get("width") or 1280, 1280, lo=1, hi=10000)
        height = _safe_int(payload.get("height") or 800, 800, lo=1, hi=10000)
        ocr_blocks = payload.get("ocr_blocks")
        ocr_blocks = ocr_blocks if isinstance(ocr_blocks, list) else []
        free_zones = payload.get("free_zones")
        free_zones = free_zones if isinstance(free_zones, list) else []
        snap_id = sw.get_snapshot_store().put(
            image_b64=img_b64,
            mime=mime,
            width=width,
            height=height,
            ocr_blocks=ocr_blocks,
            free_zones=free_zones,
        )
        self._json(200, {
            "snapshot_id": snap_id,
            "width": width,
            "height": height,
            "ocr_count": len(ocr_blocks),
            "free_zone_count": len(free_zones),
        })

    def _h_capture_local_screen(self, payload):
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        cap = sw.capture_local_macos_screen(
            max_dim=_safe_int(payload.get("max_dim") or 1280, 1280, lo=1, hi=10000),
            quality=_safe_int(payload.get("quality") or 68, 68, lo=1, hi=100),
        )
        snap_id = sw.get_snapshot_store().put(
            image_b64=cap["image_b64"],
            mime=cap["mime"],
            width=cap["width"],
            height=cap["height"],
        )
        self._json(200, {
            "snapshot_id": snap_id,
            "width": cap["width"],
            "height": cap["height"],
            "preview_data_url": f"data:{cap['mime']};base64,{cap['image_b64']}",
        })

    def _h_swarm_screen(self, payload):
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        if _canvas_negotiated_version(payload) == 2:
            self._h_swarm_screen_lesson(sw, payload)
            return
        if _canvas_negotiated(payload):
            self._h_swarm_screen_canvas(sw, payload)
            return
        if _offline_mode():
            self._offline_sse_error()
            return
        snap_id = str(payload.get("snapshot_id") or "").strip()
        snap = sw.get_snapshot_store().get(snap_id) if snap_id else None
        image_b64 = (snap or {}).get("image_b64") or str(payload.get("image_b64") or "").strip()
        mime = (snap or {}).get("mime") or str(payload.get("mime") or "image/jpeg")
        ocr_blocks = payload.get("ocr_blocks") if payload.get("ocr_blocks") is not None else (snap or {}).get("ocr_blocks") or []
        free_zones = payload.get("free_zones") if payload.get("free_zones") is not None else (snap or {}).get("free_zones") or []
        user_prompt = str(payload.get("prompt") or "")
        max_cards = _safe_int(payload.get("max_cards") or 4, 4, lo=1, hi=5)
        if not image_b64 and not ocr_blocks:
            self._json(400, {"error": "missing snapshot_id, image_b64, or ocr_blocks"})
            return
        emit, finish = self._begin_sse()
        try:
            sw.stream_screen_swarm(
                image_b64=image_b64,
                mime=mime,
                ocr_blocks=ocr_blocks,
                free_zones=free_zones,
                user_prompt=user_prompt,
                max_cards=max_cards,
                emit=emit,
            )
        except Exception as exc:
            traceback.print_exc()
            emit("error", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            finish()

    def _h_swarm_region(self, payload):
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        if _canvas_negotiated_version(payload) == 2:
            self._h_swarm_region_lesson(sw, payload)
            return
        if _canvas_negotiated(payload):
            self._h_swarm_region_canvas(sw, payload)
            return
        if _offline_mode():
            self._offline_sse_error()
            return
        crop_b64 = str(payload.get("crop_b64") or payload.get("image_b64") or "").strip()
        if not crop_b64:
            self._json(400, {"error": "missing crop_b64"})
            return
        mime = str(payload.get("mime") or "image/jpeg")
        crop_rect = payload.get("crop_rect") or {"x": 0.3, "y": 0.3, "w": 0.25, "h": 0.2}
        ocr_text = str(payload.get("ocr_text") or "")
        user_prompt = str(payload.get("prompt") or "")
        has_user_ink = bool(payload.get("has_user_ink", False))
        emit, finish = self._begin_sse()
        try:
            sw.stream_region_swarm(
                crop_b64=crop_b64,
                mime=mime,
                crop_rect=crop_rect,
                ocr_text=ocr_text,
                user_prompt=user_prompt,
                has_user_ink=has_user_ink,
                emit=emit,
            )
        except Exception as exc:
            traceback.print_exc()
            emit("error", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            finish()

    # ---------------- Canvas v1 negotiated branches ----------------

    def _run_canvas_stream(self, sw, ctx, payload, rid, session_key, mods):
        """Drive one ordered Canvas SSE stream and close the transport once."""
        scene_id = _next_scene_id()
        emit, finish = self._begin_sse()
        committed = {"done": False}

        def _commit(plan):
            if not session_key or not isinstance(plan, dict):
                return
            try:
                stored = _store_canvas_prior(
                    ctx, {"plan": plan, "request_id": rid}, payload, session_key, mods, token=rid
                )
                if stored is not None:
                    committed["done"] = True
            except Exception:
                traceback.print_exc()

        try:
            client = _get_canvas_client(payload)
            fn = getattr(sw, "stream_canvas", None)
            if fn is None:
                emit("error", {
                    "error": "canvas streaming unavailable",
                    "code": "CANVAS_UNAVAILABLE",
                    "request_id": rid,
                    "scene_id": scene_id,
                })
                return
            # The newest request in a session owns its prior; older in-flight
            # completions are rejected by the store's writer token.
            if session_key:
                _CANVAS_SESSIONS.claim(session_key, rid)
            result = fn(
                ctx, emit, client=client, request_id=rid, scene_id=scene_id, on_final=_commit
            )
            if isinstance(result, dict) and result.get("ok") and not committed["done"]:
                # Fallback for swarm implementations that don't invoke on_final.
                _commit(result.get("plan"))
        except Exception as exc:
            traceback.print_exc()
            emit("error", {
                "error": f"{type(exc).__name__}: {exc}",
                "code": "CANVAS_ERROR",
                "request_id": rid,
                "scene_id": scene_id,
            })
        finally:
            finish()

    def _h_swarm_screen_canvas(self, sw, payload):
        rid, err = _canvas_request_id(payload)
        if err is not None:
            self._json(err[0], err[1])
            return
        mods = _get_canvas_modules()
        planner = mods["planner"]
        followup = payload.get("followup") is True or payload.get("mode") == "followup"
        if followup:
            self._h_swarm_followup_canvas(payload, rid, mods)
            return
        snap_id = str(payload.get("snapshot_id") or "").strip()
        snap = sw.get_snapshot_store().get(snap_id) if snap_id else None
        image_b64 = (snap or {}).get("image_b64") or str(payload.get("image_b64") or "").strip()
        # Full-screen blocks come from the existing snapshot store; payload
        # ocr_blocks are only a fallback when the snapshot carries none.
        raw_blocks = None
        if snap is not None and isinstance(snap.get("ocr_blocks"), list):
            raw_blocks = snap.get("ocr_blocks")
        if raw_blocks is None:
            raw_blocks = payload.get("ocr_blocks") if isinstance(payload.get("ocr_blocks"), list) else []
        if not image_b64 and not raw_blocks:
            self._json(400, {"error": "missing snapshot_id, image_b64, or ocr_blocks"})
            return
        question = _clip_str(payload.get("question"), 600) or _clip_str(payload.get("prompt"), 600)
        session_key, _ephemeral = _canvas_session_key(payload, rid)
        try:
            ctx = planner.build_context(
                question=question,
                blocks=raw_blocks,
                selection=None,
                flags={"canvas_v": 1},
                session_id=session_key,
                now=time.time(),
            )
        except planner.PlanError as exc:
            self._json(400, {
                "error": exc.message or str(exc),
                "code": exc.code,
                "errors": exc.errors,
            })
            return
        self._run_canvas_stream(sw, ctx, payload, rid, session_key, mods)

    def _h_swarm_region_canvas(self, sw, payload):
        rid, err = _canvas_request_id(payload)
        if err is not None:
            self._json(err[0], err[1])
            return
        mods = _get_canvas_modules()
        planner = mods["planner"]
        contract = mods["contract"]
        crop_b64 = str(payload.get("crop_b64") or payload.get("image_b64") or "").strip()
        if not crop_b64:
            self._json(400, {
                "error": "missing crop_b64",
                "code": "INVALID_SELECTION",
            })
            return
        # Never fabricate a crop: the request must carry a real, valid one.
        crop_rect = _authorize_crop_rect(payload.get("crop_rect"))
        if crop_rect is None:
            self._json(400, {
                "error": "region requests require a valid normalized crop_rect (x, y, w, h in 0..1)",
                "code": "INVALID_SELECTION",
            })
            return
        raw_blocks = payload.get("ocr_blocks")
        if raw_blocks is None:
            raw_blocks = []
        if not isinstance(raw_blocks, list):
            self._json(400, {
                "error": "ocr_blocks must be a list of source blocks",
                "code": "INVALID_CONTEXT",
            })
            return
        # Validate the full OCR list before filtering so malformed blocks are
        # rejected instead of silently vanishing into an empty authorization.
        checked = contract.validate_source_blocks(raw_blocks)
        if not checked["ok"]:
            self._json(400, {
                "error": "ocr_blocks failed validation",
                "code": "INVALID_CONTEXT",
                "errors": checked["errors"],
            })
            return
        # Authorize OCR only inside the crop; both model-facing block
        # collections come from this single filtered set.
        authorized = _authorized_crop_blocks(checked["blocks"], crop_rect)
        user_prompt = _clip_str(payload.get("prompt"), 600)
        question = _clip_str(payload.get("question"), 600) or user_prompt
        session_key, _ephemeral = _canvas_session_key(payload, rid)
        selection = {
            "crop": crop_rect,
            "ocr_blocks": authorized,
            "verified": True,
            "prompt": user_prompt,
        }
        draw_request = _is_draw_request(payload)
        crop_image = _crop_data_url(payload, crop_b64) if draw_request else ""
        build_kwargs = {}
        if crop_image:
            try:
                if "crop_image" in inspect.signature(planner.build_context).parameters:
                    build_kwargs["crop_image"] = crop_image
            except (TypeError, ValueError):
                pass
        try:
            ctx = planner.build_context(
                question=question,
                blocks=authorized,
                selection=selection,
                flags={"canvas_v": 1, "has_user_ink": bool(payload.get("has_user_ink", False))},
                session_id=session_key,
                now=time.time(),
                **build_kwargs,
            )
        except planner.PlanError as exc:
            self._json(400, {
                "error": exc.message or str(exc),
                "code": exc.code,
                "errors": exc.errors,
            })
            return
        if crop_image and not ctx.get("crop_image"):
            # Crop-only capture (exactly the supplied crop, never widened) for
            # the planner's draw/ink interpretation call.
            ctx["crop_image"] = crop_image
        self._run_canvas_stream(sw, ctx, payload, rid, session_key, mods)

    def _h_swarm_followup_canvas(self, payload, rid, mods):
        """Separately validated text-only follow-up branch on the guarded screen route."""
        planner = mods["planner"]
        # Text-only: never accept images, crops or snapshots on this branch.
        for key in ("image_b64", "crop_b64", "screenshot_b64", "image", "screenshot", "crop", "snapshot_id"):
            val = payload.get(key)
            if val not in (None, "", [], {}):
                self._json(400, {
                    "error": "follow-up requests are text-only; no image or snapshot is accepted",
                    "code": "INVALID_FOLLOWUP",
                })
                return
        prior_request_id = payload.get("prior_request_id")
        session_key, _ephemeral = _canvas_session_key(
            payload, rid, followup=True, prior_request_id=prior_request_id
        )
        if not session_key:
            self._json(400, {
                "error": "follow-up needs an active explanation context",
                "code": "CONTEXT_MISSING",
            })
            return
        prior, status = _CANVAS_SESSIONS.get_prior(session_key)
        if status == "expired":
            self._json(400, {
                "error": "explanation context has expired",
                "code": "CONTEXT_EXPIRED",
            })
            return
        if prior is None:
            self._json(400, {
                "error": "no active explanation context for this session",
                "code": "CONTEXT_MISSING",
            })
            return
        if isinstance(prior_request_id, str) and prior_request_id and prior_request_id != prior.get("request_id"):
            self._json(400, {
                "error": "explanation context does not match the active answer",
                "code": "CONTEXT_MISSING",
            })
            return
        question = _clip_str(payload.get("question"), 600) or _clip_str(payload.get("prompt"), 600)
        if not question.strip():
            self._json(400, {"error": "missing question", "code": "INVALID_CONTEXT"})
            return
        raw_blocks = payload.get("blocks")
        if raw_blocks is not None and not isinstance(raw_blocks, list):
            self._json(400, {"error": "blocks must be a list", "code": "INVALID_CONTEXT"})
            return
        prior_ctx = dict(prior)
        # Only semantic controls survive into the model payload and store.
        controls = _sanitize_controls(payload.get("controls"))
        if controls:
            merged = _sanitize_controls(prior_ctx.get("controls") or {})
            merged.update(controls)
            prior_ctx["controls"] = merged
        else:
            prior_ctx["controls"] = _sanitize_controls(prior_ctx.get("controls") or {})
        if not raw_blocks:
            # Without current source blocks we cannot verify the old location,
            # so never let a follow-up claim it is still correct.
            prior_ctx["anchor"] = ""
            prior_ctx["source_snapshot"] = []
        try:
            ctx = planner.build_context(
                question=question,
                blocks=raw_blocks,
                prior=prior_ctx,
                flags={"canvas_v": 1, "followup": True},
                now=time.time(),
                session_id=session_key,
                followup=True,
            )
        except planner.PlanError as exc:
            code = exc.code if exc.code in ("CONTEXT_MISSING", "CONTEXT_EXPIRED") else "INVALID_CONTEXT"
            self._json(400, {
                "error": exc.message or str(exc),
                "code": code,
                "errors": exc.errors,
            })
            return
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        self._run_canvas_stream(sw, ctx, payload, rid, session_key, mods)

    # ---------------- Canvas v2 (generative diagrams) branches ----------------

    def _run_lesson_stream(self, sw, ctx, payload, rid, session_key):
        """Drive one ordered lesson SSE stream and close the transport once."""
        lesson_id = _next_lesson_id()
        sse_emit, finish = self._begin_sse()
        committed = {"done": False}
        gone = threading.Event()

        def emit(event, obj):
            # Stop, Clear, a Space switch or supersession drop the connection:
            # raising here unwinds the model stream and closes the upstream
            # request instead of paying for a lesson nobody will see.
            if gone.is_set() or not sse_emit(event, obj):
                gone.set()
                raise _ClientGone()

        def _commit(lesson):
            if not session_key or not isinstance(lesson, dict) or gone.is_set():
                return
            try:
                stored = _store_lesson_prior(
                    ctx, lesson, payload, session_key, token=rid,
                    request_id=rid, lesson_id=lesson_id,
                )
                if stored is not None:
                    committed["done"] = True
            except Exception:
                traceback.print_exc()

        try:
            ls_mod = _get_lesson_stream()
            fn = getattr(ls_mod, "stream_lesson_canvas", None) if ls_mod is not None else None
            if fn is None:
                emit("error", {
                    "error": "lesson streaming unavailable",
                    "code": "LESSON_UNAVAILABLE",
                    "request_id": rid,
                    "lesson_id": lesson_id,
                })
                return
            # The newest request in a session owns its prior.
            if session_key:
                _CANVAS_SESSIONS.claim(session_key, rid)
            client = _get_lesson_client(ctx)
            result = fn(
                ctx, emit, client=client, request_id=rid, lesson_id=lesson_id,
                on_final=_commit,
            )
            if isinstance(result, dict) and result.get("ok") and not result.get("quiet") \
                    and not committed["done"]:
                _commit(result.get("lesson"))
        except _ClientGone:
            pass
        except Exception as exc:
            if gone.is_set():
                return
            traceback.print_exc()
            try:
                emit("error", {
                    "error": f"{type(exc).__name__}: {exc}",
                    "code": "LESSON_ERROR",
                    "request_id": rid,
                    "lesson_id": lesson_id,
                })
            except _ClientGone:
                pass
        finally:
            finish()

    def _h_swarm_screen_lesson(self, sw, payload):
        """Canvas v2 full-screen branch (ask / automatic / followup)."""
        rid, err = _canvas_request_id(payload)
        if err is not None:
            self._json(err[0], err[1])
            return
        mods = _get_lesson_modules()
        planner = mods["planner"]
        if payload.get("followup") is True or payload.get("mode") == "followup":
            self._h_swarm_followup_lesson(payload, rid, mods)
            return
        snap_id = str(payload.get("snapshot_id") or "").strip()
        snap = sw.get_snapshot_store().get(snap_id) if snap_id else None
        image_b64 = (snap or {}).get("image_b64") or str(payload.get("image_b64") or "").strip()
        raw_blocks = None
        if snap is not None and isinstance(snap.get("ocr_blocks"), list):
            raw_blocks = snap.get("ocr_blocks")
        if raw_blocks is None:
            raw_blocks = payload.get("ocr_blocks") if isinstance(payload.get("ocr_blocks"), list) else []
        if not image_b64 and not raw_blocks:
            self._json(400, {"error": "missing snapshot_id, image_b64, or ocr_blocks"})
            return
        question = _clip_str(payload.get("question"), 600) or _clip_str(payload.get("prompt"), 600)
        session_key, _ephemeral = _canvas_session_key(payload, rid)
        # A typed question or an explicit manual press (automatic: false) is an
        # ask; only a background scan may stay quiet.
        manual = question.strip() or payload.get("automatic") is False
        kind = "ask" if manual else "automatic"
        flags = {}
        tone = _sanitize_tone(payload.get("tone"))
        if tone is not None:
            flags["tone"] = tone
        try:
            ctx = planner.build_lesson_context(
                kind=kind,
                question=question,
                blocks=raw_blocks,
                selection=None,
                flags=flags,
                session_id=session_key or "",
                now=time.time(),
            )
        except planner.LessonPlanError as exc:
            self._json(400, {
                "error": exc.message or str(exc),
                "code": exc.code,
                "errors": exc.errors,
            })
            return
        self._run_lesson_stream(sw, ctx, payload, rid, session_key)

    def _h_swarm_region_lesson(self, sw, payload):
        """Canvas v2 circle branch — the blank circle is a full teach request."""
        rid, err = _canvas_request_id(payload)
        if err is not None:
            self._json(err[0], err[1])
            return
        mods = _get_lesson_modules()
        planner = mods["planner"]
        contract = mods["contract"]
        crop_b64 = str(payload.get("crop_b64") or payload.get("image_b64") or "").strip()
        if not crop_b64:
            self._json(400, {
                "error": "missing crop_b64",
                "code": "INVALID_SELECTION",
            })
            return
        crop_rect = _authorize_crop_rect(payload.get("crop_rect"))
        if crop_rect is None:
            self._json(400, {
                "error": "region requests require a valid normalized crop_rect (x, y, w, h in 0..1)",
                "code": "INVALID_SELECTION",
            })
            return
        raw_blocks = payload.get("ocr_blocks")
        if raw_blocks is None:
            raw_blocks = []
        if not isinstance(raw_blocks, list):
            self._json(400, {
                "error": "ocr_blocks must be a list of source blocks",
                "code": "INVALID_CONTEXT",
            })
            return
        checked = contract.validate_source_blocks(raw_blocks)
        if not checked["ok"]:
            self._json(400, {
                "error": "ocr_blocks failed validation",
                "code": "INVALID_CONTEXT",
                "errors": checked["errors"],
            })
            return
        authorized = _authorized_crop_blocks(checked["blocks"], crop_rect)
        user_prompt = _clip_str(payload.get("prompt"), 600)
        question = _clip_str(payload.get("question"), 600) or user_prompt
        session_key, _ephemeral = _canvas_session_key(payload, rid)
        selection = {
            "crop": crop_rect,
            "ocr_blocks": authorized,
            "verified": True,
            "prompt": user_prompt,
        }
        has_ink = _is_draw_request(payload)
        flags = {"canvas_v": 2, "has_user_ink": has_ink}
        tone = _sanitize_tone(payload.get("tone"))
        if tone is not None:
            flags["tone"] = tone
        table_scan = _reconstruct_circled_table(payload, crop_b64, authorized, crop_rect)
        reconstruction = table_scan.get("reconstruction") if isinstance(table_scan, dict) else None
        classification = table_scan.get("classification") if isinstance(table_scan, dict) else None
        if isinstance(classification, dict):
            selection["_crop_classification"] = classification
        if isinstance(reconstruction, dict) and _valid_table(reconstruction.get("table")):
            selection["table"] = _sanitize_table(reconstruction["table"])
            meta = reconstruction.get("meta") or {}
            flags["has_structured_table"] = True
            flags["table_reconstruction_ms"] = float(meta.get("elapsed_ms") or 0.0)
            flags["table_model_ms"] = float(meta.get("inference_ms") or 0.0)
            flags["table_reconstruction_rows"] = int(meta.get("rows") or 0)
            flags["table_reconstruction_columns"] = int(meta.get("columns") or 0)
        # Quick Explain is negotiated only on the v2 Circle route and only when
        # the server switch is on and the request opts in with an explicit bool.
        if _quick_explain_flag_on() and payload.get("quick_explain") is True:
            flags["quick_explain"] = True
            if _quick_writer_mode() == "brief" and payload.get("quick_writer") == "brief":
                flags["quick_writer"] = "brief"
        try:
            ctx = planner.build_lesson_context(
                kind="circle",
                question=question,
                blocks=authorized,
                selection=selection,
                flags=flags,
                session_id=session_key or "",
                now=time.time(),
                crop_image=_crop_data_url(payload, crop_b64),
            )
        except planner.LessonPlanError as exc:
            self._json(400, {
                "error": exc.message or str(exc),
                "code": exc.code,
                "errors": exc.errors,
            })
            return
        self._run_lesson_stream(sw, ctx, payload, rid, session_key)

    def _h_swarm_followup_lesson(self, payload, rid, mods):
        """Canvas v2 text-only follow-up about the active lesson."""
        planner = mods["planner"]
        for key in ("image_b64", "crop_b64", "screenshot_b64", "image", "screenshot", "crop", "snapshot_id"):
            val = payload.get(key)
            if val not in (None, "", [], {}):
                self._json(400, {
                    "error": "follow-up requests are text-only; no image or snapshot is accepted",
                    "code": "INVALID_FOLLOWUP",
                })
                return
        prior_request_id = payload.get("prior_request_id")
        session_key, _ephemeral = _canvas_session_key(
            payload, rid, followup=True, prior_request_id=prior_request_id
        )
        if not session_key:
            self._json(400, {
                "error": "follow-up needs an active lesson context",
                "code": "CONTEXT_MISSING",
            })
            return
        prior, status = _CANVAS_SESSIONS.get_prior(session_key)
        if status == "expired":
            self._json(400, {
                "error": "lesson context has expired",
                "code": "CONTEXT_EXPIRED",
            })
            return
        if prior is None:
            self._json(400, {
                "error": "no active lesson context for this session",
                "code": "CONTEXT_MISSING",
            })
            return
        if isinstance(prior_request_id, str) and prior_request_id and prior_request_id != prior.get("request_id"):
            self._json(400, {
                "error": "lesson context does not match the active answer",
                "code": "CONTEXT_MISSING",
            })
            return
        question = _clip_str(payload.get("question"), 600) or _clip_str(payload.get("prompt"), 600)
        if not question.strip():
            self._json(400, {"error": "missing question", "code": "INVALID_CONTEXT"})
            return
        raw_blocks = payload.get("blocks")
        if raw_blocks is not None and not isinstance(raw_blocks, list):
            self._json(400, {"error": "blocks must be a list", "code": "INVALID_CONTEXT"})
            return
        prior_ctx = dict(prior)
        params = _sanitize_lesson_params(payload.get("params"))
        if params:
            merged = _sanitize_lesson_params(prior_ctx.get("params") or {})
            merged.update(params)
            prior_ctx["params"] = merged
        if not raw_blocks:
            prior_ctx["source_snapshot"] = []
        try:
            ctx = planner.build_lesson_context(
                kind="followup",
                question=question,
                blocks=raw_blocks,
                prior=prior_ctx,
                session_id=session_key or "",
                now=time.time(),
                followup=True,
            )
        except planner.LessonPlanError as exc:
            code = exc.code if exc.code in ("CONTEXT_MISSING", "CONTEXT_EXPIRED") else "INVALID_CONTEXT"
            self._json(400, {
                "error": exc.message or str(exc),
                "code": code,
                "errors": exc.errors,
            })
            return
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        self._run_lesson_stream(sw, ctx, payload, rid, session_key)

    def _h_lesson_warm(self, payload):
        """Circle mode opened: establish one warm upstream connection (opt-in).

        Connection establishment only — no request body, capture or generation.
        HONEYCOMB_WARM_CONNECTION=1 enables; when off this is a no-op that
        touches no client and opens no socket. Offline mode skips it too.
        """
        status = _warm_lesson_connection()
        self._json(200, {
            "ok": True,
            "warmed": status in ("warmed", "already_warm"),
            "status": status,
        })

    def _h_lesson_illustration(self, payload):
        """Generate a single Living Notebook illustration via image_gen."""
        if _offline_mode():
            self._json(503, {"ok": False, "error": "offline mode"})
            return
        contract = _get_lesson_modules()["contract"]
        min_prompt = contract.LIMITS["min_prompt_ill"]
        max_prompt = contract.LIMITS["max_prompt_ill"]

        raw_prompt = payload.get("prompt")
        if not isinstance(raw_prompt, str):
            self._json(400, {"ok": False, "error": "prompt must be a string"})
            return
        prompt = raw_prompt.strip()
        if len(prompt) < min_prompt or len(prompt) > max_prompt:
            self._json(400, {
                "ok": False,
                "error": f"prompt must be {min_prompt}..{max_prompt} characters",
            })
            return

        style = payload.get("style")
        if style is None:
            style = "editorial_ink"
        elif not isinstance(style, str) or style not in contract.ILLUSTRATION_STYLES:
            self._json(400, {
                "ok": False,
                "error": f"style must be one of {', '.join(contract.ILLUSTRATION_STYLES)}",
            })
            return

        tone = payload.get("tone")
        if tone is None:
            tone = "light"
        elif not isinstance(tone, str) or tone not in ("light", "dark"):
            self._json(400, {"ok": False, "error": "tone must be light or dark"})
            return

        aspect = payload.get("aspect")
        if aspect is None:
            aspect = "4:3"
        elif not isinstance(aspect, str) or aspect not in contract.ILLUSTRATION_ASPECTS:
            self._json(400, {
                "ok": False,
                "error": f"aspect must be one of {', '.join(contract.ILLUSTRATION_ASPECTS)}",
            })
            return

        image_gen_mod = _get_image_gen()
        try:
            configured = bool(image_gen_mod is not None and image_gen_mod.is_configured())
        except Exception:
            configured = False
        if not configured:
            self._json(503, {"ok": False, "error": "image generation not configured"})
            return

        res = image_gen_mod.generate_illustration(
            prompt, style=style, tone=tone, aspect=aspect
        )
        if not isinstance(res, dict) or not res.get("ok"):
            err = res.get("error") if isinstance(res, dict) else None
            self._json(502, {"ok": False, "error": str(err or "image generation failed")})
            return
        self._json(200, {
            "ok": True,
            "data_url": res["data_url"],
            "mime": res["mime"],
            "width": res["width"],
            "height": res["height"],
            "elapsed_ms": res["elapsed_ms"],
            "cached": bool(res.get("cached")),
            "model": res.get("model", ""),
        })

    def _h_context_clear(self, payload):
        """Revoke a session's stored follow-up prior (Clear / Dismiss)."""
        keys = []
        for field in ("session", "session_id", "prior_request_id"):
            val = payload.get(field)
            if isinstance(val, str) and val.strip():
                k = _clip_str(val, 128).strip()
                if k and k not in keys:
                    keys.append(k)
        if not keys:
            self._json(400, {"error": "missing session", "code": "INVALID_CONTEXT"})
            return
        for k in keys:
            _CANVAS_SESSIONS.revoke(k)
        self._json(200, {"ok": True, "cleared": keys})

    def _h_swarm_deepen(self, payload):
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        if _offline_mode():
            self._offline_sse_error()
            return
        # Legacy follow-ups are text-only: never forward screen images or raw OCR.
        for key in ("image_b64", "crop_b64", "screenshot_b64", "image", "screenshot", "crop", "ocr_blocks", "ocr_text"):
            val = payload.get(key)
            if val not in (None, "", [], {}):
                self._json(400, {
                    "error": "deepen accepts text only; screen images and raw OCR are not allowed",
                    "code": "TEXT_ONLY",
                })
                return
        term = _clip_str(payload.get("term"), 80).strip() or "Concept"
        context = _clip_str(payload.get("context"), 2000)
        prompt = _clip_str(payload.get("prompt"), 2000)
        anchor_rect = _safe_rect(payload.get("anchor_rect"))
        emit, finish = self._begin_sse()
        try:
            sw.stream_deepen_swarm(
                term=term,
                context=context,
                prompt=prompt,
                anchor_rect=anchor_rect,
                emit=emit,
            )
        except Exception as exc:
            traceback.print_exc()
            emit("error", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            finish()

    def _h_swarm_autopilot(self, payload):
        sw = _get_swarm()
        if sw is None:
            self._json(503, {"error": "swarm_engine unavailable"})
            return
        if _offline_mode():
            self._offline_sse_error()
            return
        snap_id = str(payload.get("snapshot_id") or "").strip()
        snap = sw.get_snapshot_store().get(snap_id) if snap_id else None
        image_b64 = (snap or {}).get("image_b64") or str(payload.get("image_b64") or "").strip()
        mime = (snap or {}).get("mime") or str(payload.get("mime") or "image/jpeg")
        ocr_blocks = payload.get("ocr_blocks") if payload.get("ocr_blocks") is not None else (snap or {}).get("ocr_blocks") or []
        goal = str(payload.get("goal") or "Walk through the key technical concepts on screen")
        step_index = _safe_int(payload.get("step_index") or 0, 0, lo=0, hi=10000)
        history = payload.get("history") or []
        if not image_b64 and not ocr_blocks:
            self._json(400, {"error": "missing snapshot_id, image_b64, or ocr_blocks"})
            return
        emit, finish = self._begin_sse()
        try:
            sw.stream_autopilot_step(
                image_b64=image_b64,
                mime=mime,
                goal=goal,
                step_index=step_index,
                history=history,
                ocr_blocks=ocr_blocks,
                emit=emit,
            )
        except Exception as exc:
            traceback.print_exc()
            emit("error", {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            finish()


class HoneycombServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True
    allowed_port = None
    extra_hosts = ()

    def __init__(self, address, handler, *, extension_id=None, extension_token=None):
        if address[0] not in ("127.0.0.1", "localhost", "::1"):
            raise ValueError("Honeycomb only supports loopback binding")
        if bool(extension_id) != bool(extension_token):
            raise ValueError("Set both the extension ID and pairing token")
        if extension_id and not re.fullmatch(r"[a-p]{32}", extension_id):
            raise ValueError("Invalid Chrome extension ID")
        self.extension_origin = f"chrome-extension://{extension_id}" if extension_id else None
        self.extension_token = extension_token
        super().__init__(address, handler)
        port = self.server_address[1]
        self.allowed_port = port
        self.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}"}
        if port == 80:
            self.allowed_hosts.update(("127.0.0.1", "localhost", "[::1]"))


def _valid_table(table):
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


def _sanitize_table(table):
    width = len(table.get("header") or [])
    return {
        "title": _clip_str(table.get("title"), 160),
        "header": [_clip_str(cell, 500) for cell in (table.get("header") or [])[:24]],
        "rows": [
            [_clip_str(cell, 500) for cell in row[:width]]
            for row in (table.get("rows") or [])[:200]
        ],
    }


def _valid_paragraph(paragraph):
    return (
        isinstance(paragraph, dict)
        and isinstance(paragraph.get("text", ""), str)
        and type(paragraph.get("id")) in (str, int, type(None))
        and ("table" not in paragraph or _valid_table(paragraph.get("table")))
        and all(type(paragraph.get(key, 0)) in (int, float)
                and -1e9 <= paragraph.get(key, 0) <= 1e9
                for key in ("top", "height"))
    )


def main():
    ap = argparse.ArgumentParser(description="Honeycomb Marginalia Reader backend")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    if inference.PROVIDER == "modal" and not _offline_mode():
        try:
            inference.api_key()
        except ValueError as exc:
            ap.error(str(exc))

    try:
        httpd = HoneycombServer(
            (args.host, args.port), Handler,
            extension_id=os.environ.get("HONEYCOMB_EXTENSION_ID"),
            extension_token=os.environ.get("HONEYCOMB_EXTENSION_TOKEN"),
        )
    except ValueError as exc:
        ap.error(str(exc))
    dec_status = "loaded" if _get_decision() is not None else "fallback mode"
    sw = _get_swarm()
    sw_status = "loaded" if sw is not None else "unavailable"
    modal_configured = "MODAL_LLM_BASE_URL" in os.environ or "MODAL_LLM_MODEL" in os.environ
    if sw is not None and not _offline_mode() and not modal_configured:
        threading.Thread(target=sw.prewarm_swarm_pool, args=(16,), daemon=True).start()
    provider_label = "provider=Modal" if modal_configured else f"model='{inference.MODEL}'"
    print(
        f"[honeycomb] serving http://{args.host}:{args.port} "
        f"({provider_label}, decision={dec_status}, swarm={sw_status})",
        flush=True,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[honeycomb] shutting down", flush=True)
    finally:
        httpd.server_close()
        if _NEXUS_CLIENT is not None:
            _NEXUS_CLIENT.close()


if __name__ == "__main__":
    main()
