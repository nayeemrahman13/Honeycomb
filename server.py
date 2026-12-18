"""Honeycomb Marginalia Reader & Chrome Extension live streaming backend.

Pure Python 3.14 stdlib (ThreadingHTTPServer). Every runtime Fireworks call
strictly uses model="auto" and reasoning_effort="none".
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib
import json
import os
from pathlib import Path
import re
import ssl
import sys
import threading
import time
import traceback

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import render
from rich_nexus import (
    KINDS,
    RESPONSE_FORMAT,
    RichNexus,
    SYSTEM_PROMPT,
    THEMES,
    validate_rich_plan,
)
from svg_lint import lint_svg

FIREWORKS_HOST = "api.fireworks.ai"
FIREWORKS_PATH = "/inference/v1/chat/completions"

_API_KEY = None
_API_KEY_LOCK = threading.Lock()
_NEXUS_CLIENT = None
_NEXUS_LOCK = threading.Lock()
_DECISION_MOD = None
_DECISION_LOCK = threading.Lock()


def _ssl_context():
    ctx = ssl.create_default_context()
    if os.path.isfile("/etc/ssl/cert.pem"):
        ctx.load_verify_locations("/etc/ssl/cert.pem")
    return ctx


def _load_key():
    """Load Fireworks API key once via doe_nexus.load_api_key (never logged)."""
    global _API_KEY
    with _API_KEY_LOCK:
        if _API_KEY is None:
            from doe_nexus import load_api_key
            _API_KEY = load_api_key()
        return _API_KEY


def _get_nexus():
    """Return a warm, thread-safe RichNexus client singleton."""
    global _NEXUS_CLIENT
    with _NEXUS_LOCK:
        if _NEXUS_CLIENT is None:
            _NEXUS_CLIENT = RichNexus(_load_key(), timeout=25, pool_size=16)
        return _NEXUS_CLIENT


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


def _normalize_diagram(diag):
    """Ensure a diagram dict has svg_inline (str) and svg_us."""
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
    return diag


def _fireworks_headers(api_key, accept="application/json"):
    return {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": accept,
    }


def _fireworks_post(payload, api_key, timeout=60):
    conn = http.client.HTTPSConnection(FIREWORKS_HOST, context=_ssl_context(), timeout=timeout)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        conn.request("POST", FIREWORKS_PATH, body=body, headers=_fireworks_headers(api_key))
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", "replace")
        status = resp.status
    finally:
        conn.close()
    if status != 200:
        raise RuntimeError(f"Fireworks HTTP {status}: {raw[:300]}")
    return json.loads(raw)


def _fireworks_stream(payload, api_key, timeout=90):
    conn = http.client.HTTPSConnection(FIREWORKS_HOST, context=_ssl_context(), timeout=timeout)
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    conn.request(
        "POST",
        FIREWORKS_PATH,
        body=body,
        headers=_fireworks_headers(api_key, accept="text/event-stream"),
    )
    resp = conn.getresponse()
    if resp.status != 200:
        raw = resp.read().decode("utf-8", "replace")
        conn.close()
        raise RuntimeError(f"Fireworks HTTP {resp.status}: {raw[:300]}")
    return conn, resp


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
        text = " ".join(str(p.get("text") or "").split())
        if len(text) < 40:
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
        plan = client.plan_topic(term, text[:1200])
        svg_inline, svg_us, full_svg = _compile_svg(
            plan["kind"], term, plan["items"], meta=plan.get("meta")
        )
        return {
            "paragraph_id": p.get("id", f"p-{idx}"),
            "term": term,
            "anchor_phrase": term,
            "reason": "High visualizable mechanism/concept density",
            "top": top,
            "placement": placement,
            "score": round(score, 3),
            "kind": plan["kind"],
            "theme": plan["theme"],
            "subtitle": plan["subtitle"],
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
            "kind": plan["kind"],
            "theme": plan["theme"],
            "subtitle": plan["subtitle"],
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


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "HoneycombMarginalia/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("[honeycomb] " + (fmt % args) + "\n")

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Max-Age", "86400")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code, obj):
        self._send(code, json.dumps(obj, ensure_ascii=False))

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return None

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _serve_html(self, filename):
        p = BASE_DIR / filename
        if not p.is_file():
            self._json(404, {"error": f"{filename} not found"})
            return
        self._send(200, p.read_bytes(), "text/html; charset=utf-8")

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._serve_html("reader.html")
        elif path == "/gallery":
            self._serve_html("gallery.html")
        elif path == "/api/health":
            self._json(200, {
                "ok": True,
                "model": "auto",
                "open_weights": True,
                "has_decision": _get_decision() is not None,
                "endpoints": [
                    "/",
                    "/gallery",
                    "/api/health",
                    "/api/analyze-page",
                    "/api/stream-explain",
                    "/api/voice",
                    "/api/race",
                ],
            })
        else:
            self._json(404, {"error": "not found", "path": path})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        routes = {
            "/api/analyze-page": self._h_analyze_page,
            "/api/stream-explain": self._h_stream_explain,
            "/api/voice": self._h_voice,
            "/api/race": self._h_race,
        }
        fn = routes.get(path)
        if fn is None:
            self._json(404, {"error": "not found", "path": path})
            return
        payload = self._read_json()
        if payload is None:
            self._json(400, {"error": "invalid JSON body"})
            return
        try:
            fn(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            traceback.print_exc()
            try:
                self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
            except Exception:
                pass

    # ---------------- POST /api/analyze-page ----------------

    def _h_analyze_page(self, payload):
        paragraphs = payload.get("paragraphs") or []
        margin_px = int(payload.get("margin_px", 360))
        max_slots = max(1, min(8, int(payload.get("max_slots", 4))))
        dec = _get_decision()
        if dec is not None and hasattr(dec, "analyze_article"):
            result = dec.analyze_article(
                paragraphs,
                margin_px=margin_px,
                max_slots=max_slots,
                api_key=_load_key(),
            )
            if isinstance(result, dict):
                for d in result.get("diagrams") or []:
                    _normalize_diagram(d)
            self._json(200, result)
            return
        result = _fallback_analyze_page(paragraphs, margin_px, max_slots)
        self._json(200, result)

    # ---------------- POST /api/stream-explain ----------------

    def _h_stream_explain(self, payload):
        term = str(payload.get("term") or "").strip() or "Concept"
        excerpt = str(payload.get("excerpt") or "").strip()
        api_key = _load_key()

        req = {
            "model": "auto",
            "stream": True,
            "reasoning_effort": "none",
            "temperature": 0,
            "max_tokens": 560,
            "response_format": RESPONSE_FORMAT,
            "stream_options": {"include_usage": True},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": json.dumps(
                        {"term": term, "excerpt": excerpt[:3000]},
                        ensure_ascii=False,
                    ),
                },
            ],
        }

        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        t0 = time.perf_counter()

        def emit(event, obj):
            data = json.dumps(obj, ensure_ascii=False)
            chunk = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
            self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii") + chunk + b"\r\n")
            self.wfile.flush()

        def elapsed_ms():
            return round((time.perf_counter() - t0) * 1000.0, 1)

        def compile_partial(kind, theme, subtitle, items):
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
            while len(padded) < 3:
                padded.append({
                    "label": f"Stage {len(padded) + 1}",
                    "body": "Streaming from Fireworks Nexus…",
                    "icon": "spark",
                    "stat": "…",
                })
            meta = {
                "theme": safe_theme,
                "subtitle": subtitle or term,
                "icons": [it["icon"] for it in padded],
                "stats": [it["stat"] for it in padded],
                "modes": [],
                "gauges": [],
            }
            try:
                inline, us, _ = _compile_svg(safe_kind, term, padded[:4], meta=meta)
                return inline, us
            except Exception:
                return "", 0.0

        buf = ""
        frame_sent = False
        emitted_items = 0
        usage = {}
        model_used = "auto"

        try:
            conn, resp = _fireworks_stream(req, api_key)
            try:
                sse_buf = ""
                while True:
                    raw_chunk = resp.read(512)
                    if not raw_chunk:
                        break
                    sse_buf += raw_chunk.decode("utf-8", "replace")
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
                                svg_skel, svg_us = compile_partial(k, th, sub, [])
                                emit("frame", {
                                    "term": term,
                                    "kind": k,
                                    "theme": th,
                                    "subtitle": sub,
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
                            for idx in range(emitted_items, len(found_items)):
                                svg_part, svg_us = compile_partial(k, th, sub, found_items[:idx + 1])
                                emit("item", {
                                    "index": idx,
                                    "item": found_items[idx],
                                    "items_so_far": idx + 1,
                                    "elapsed_ms": elapsed_ms(),
                                    "svg": svg_part,
                                    "svg_us": svg_us,
                                })
                            emitted_items = len(found_items)
            finally:
                conn.close()

            parsed = json.loads(buf)
            plan = validate_rich_plan(parsed)
            svg_inline, svg_us, _ = _compile_svg(
                plan["kind"], term, plan["items"], meta=plan.get("meta")
            )
            emit("done", {
                "term": term,
                "kind": plan["kind"],
                "theme": plan["theme"],
                "subtitle": plan["subtitle"],
                "items": plan["items"],
                "modes": plan["modes"],
                "gauges": plan["gauges"],
                "meta": plan["meta"],
                "svg": svg_inline,
                "svg_us": svg_us,
                "wall_ms": elapsed_ms(),
                "model": model_used,
                "model_requested": "auto",
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "total_tokens": int(usage.get("total_tokens", 0)),
            })
        except Exception as exc:
            traceback.print_exc()
            try:
                emit("error", {"error": f"{type(exc).__name__}: {exc}"})
            except Exception:
                pass
        finally:
            try:
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()
            except Exception:
                pass

    # ---------------- POST /api/voice ----------------

    def _h_voice(self, payload):
        transcript = str(payload.get("transcript") or "").strip()
        active_paragraph = payload.get("active_paragraph") or {}
        existing_diagrams = payload.get("existing_diagrams") or []
        if not transcript:
            self._json(400, {"error": "empty transcript"})
            return
        dec = _get_decision()
        if dec is not None and hasattr(dec, "voice_resolve"):
            result = dec.voice_resolve(
                transcript,
                active_paragraph,
                existing_diagrams=existing_diagrams,
                api_key=_load_key(),
            )
            if isinstance(result, dict) and isinstance(result.get("diagram"), dict):
                _normalize_diagram(result["diagram"])
            self._json(200, result)
            return
        result = _fallback_voice_resolve(transcript, active_paragraph, existing_diagrams)
        self._json(200, result)

    # ---------------- POST /api/race ----------------

    def _h_race(self, payload):
        term = str(payload.get("term") or "").strip() or "Heat pump"
        excerpt = str(payload.get("excerpt") or "").strip()
        api_key = _load_key()

        def run_raw():
            t0 = time.perf_counter()
            prompt = (
                "Output ONLY raw standalone SVG XML (no prose, no markdown fences). "
                'Start with <svg xmlns="http://www.w3.org/2000/svg" width="440" height="320" '
                'viewBox="0 0 440 320"> and end with </svg>. '
                f"Illustrate '{term}' accurately based on this excerpt:\n{excerpt[:2500]}"
            )
            resp = _fireworks_post(
                {
                    "model": "auto",
                    "reasoning_effort": "none",
                    "temperature": 0,
                    "max_tokens": 1600,
                    "messages": [
                        {"role": "system", "content": "You output raw SVG XML only."},
                        {"role": "user", "content": prompt},
                    ],
                },
                api_key,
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
                "model": resp.get("model", "auto"),
                "prompt_tokens": int(usage.get("prompt_tokens", 0)),
                "completion_tokens": int(usage.get("completion_tokens", 0)),
                "tokens": int(usage.get("total_tokens", 0)),
                "violations": violations,
                "violation_count": len(violations),
            }

        def run_honeycomb():
            t0 = time.perf_counter()
            client = _get_nexus()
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
                "model": plan.get("model", "auto"),
                "prompt_tokens": int(plan.get("prompt_tokens", 0)),
                "completion_tokens": int(plan.get("completion_tokens", 0)),
                "tokens": int(plan.get("total_tokens", 0)),
                "violations": violations,
                "violation_count": len(violations),
                "plan": {
                    "kind": plan["kind"],
                    "theme": plan["theme"],
                    "subtitle": plan["subtitle"],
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


class HoneycombServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main():
    ap = argparse.ArgumentParser(description="Honeycomb Marginalia Reader backend")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    httpd = HoneycombServer((args.host, args.port), Handler)
    dec_status = "loaded" if _get_decision() is not None else "fallback mode"
    print(
        f"[honeycomb] serving http://{args.host}:{args.port} "
        f"(model='auto', decision={dec_status})",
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
