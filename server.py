"""Honeycomb Marginalia Reader & Chrome Extension live streaming backend.

Pure Python 3.14 stdlib (ThreadingHTTPServer). Every runtime Fireworks call
strictly uses model="auto" and reasoning_effort="none".
"""
import argparse
import codecs
from concurrent.futures import ThreadPoolExecutor
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import time
import traceback

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import decision
import render
from rich_nexus import (
    ITEM_COUNTS,
    KINDS,
    RESPONSE_FORMAT,
    RichNexus,
    SYSTEM_PROMPT,
    THEMES,
    validate_rich_plan,
)
from svg_lint import lint_svg

_API_KEY = None
_API_KEY_LOCK = threading.Lock()
_NEXUS_CLIENT = None
_NEXUS_LOCK = threading.Lock()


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
    timeout = 10

    def log_message(self, fmt, *args):
        sys.stderr.write("[honeycomb] " + (fmt % args) + "\n")

    def _cors(self):
        origin = self.headers.get("Origin")
        self.send_header("Vary", "Origin")
        if (self.headers.get("Host", "").lower() not in self.server.allowed_hosts
                or not origin or origin not in self._allowed_origins()):
            return
        self.send_header("Access-Control-Allow-Origin", origin)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        self.send_header("Access-Control-Max-Age", "86400")

    def _allowed_origins(self):
        return {f"http://{self.headers.get('Host', '').lower()}", self.server.extension_origin}

    def _reject(self, code, message):
        self.close_connection = True
        self._json(code, {"error": message})
        return False

    def _check_request(self, *, post=False):
        hosts = self.headers.get_all("Host", [])
        if len(hosts) != 1 or hosts[0].lower() not in self.server.allowed_hosts:
            return self._reject(403, "Host not allowed")
        origins = self.headers.get_all("Origin", [])
        if len(origins) > 1 or (origins and origins[0] not in self._allowed_origins()):
            return self._reject(403, "Origin not allowed")
        if post and origins != [f"http://{hosts[0].lower()}"]:
            token = self.server.extension_token
            auth = self.headers.get_all("Authorization", [])
            if (not token or len(auth) != 1
                    or not hmac.compare_digest(auth[0].encode(), f"Bearer {token}".encode())):
                return self._reject(403, "Extension pairing token required")
        return True

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=()):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self._cors()
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        for name, value in headers:
            self.send_header(name, value)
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
        if self.headers.get_all("Transfer-Encoding"):
            self._reject(400, "Transfer-Encoding is not supported")
            return None
        types = self.headers.get_all("Content-Type", [])
        if len(types) != 1 or self.headers.get_content_type() != "application/json":
            self._reject(415, "Expected application/json")
            return None
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]+", lengths[0]):
            self._reject(400, "Expected one valid Content-Length")
            return None
        digits = lengths[0].lstrip("0")
        if len(digits) > 7 or int(digits or "0") > 1_048_576:
            self._reject(413, "Request body too large")
            return None
        length = int(digits or "0")
        try:
            raw = self.rfile.read(length)
        except TimeoutError:
            self._reject(408, "Request body timed out")
            return None
        try:
            data = json.loads(raw.decode("utf-8"))
            if len(raw) != length or not isinstance(data, dict):
                raise ValueError("expected a complete JSON object")
            return data
        except (ValueError, RecursionError):
            self._reject(400, "Invalid JSON body")
            return None

    def do_OPTIONS(self):
        if self._check_request():
            self.close_connection = True
            self._send(204, b"")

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
                        "style-src 'unsafe-inline'; img-src 'self' blob: data:; "
                        "connect-src 'self'; base-uri 'none'; frame-ancestors 'none'"),)
        self._send(200, body, "text/html; charset=utf-8", headers)

    def do_GET(self):
        if not self._check_request():
            return
        if self.headers.get_all("Transfer-Encoding") or self.headers.get_all("Content-Length", []) not in ([], ["0"]):
            self._reject(400, "Unexpected request body")
            return
        path = self.path.split("?", 1)[0]
        if path == "/":
            self._serve_html("reader.html")
        elif path == "/gallery":
            self._serve_html("gallery.html")
        elif path == "/diagram-controls.js":
            self._send(200, (BASE_DIR / "extension" / "diagram-controls.js").read_bytes(),
                       "text/javascript; charset=utf-8")
        elif path == "/api/health":
            try:
                _load_key()
            except (KeyError, OSError, UnicodeError):
                degraded = "Fireworks key not configured"
            else:
                degraded = None
            self._json(200, {
                "ok": True,
                "model": "auto",
                "open_weights": True,
                "has_decision": True,
                "degraded": degraded,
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
        if not self._check_request(post=True):
            return
        path = self.path.split("?", 1)[0]
        routes = {
            "/api/analyze-page": self._h_analyze_page,
            "/api/stream-explain": self._h_stream_explain,
            "/api/voice": self._h_voice,
            "/api/race": self._h_race,
        }
        fn = routes.get(path)
        if fn is None:
            self._reject(404, "Not found")
            return
        payload = self._read_json()
        if payload is None:
            return
        try:
            fn(payload)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            traceback.print_exc()
            try:
                self._json(500, {"error": "Request failed"})
            except Exception:
                pass

    # ---------------- POST /api/analyze-page ----------------

    def _h_analyze_page(self, payload):
        paragraphs = payload.get("paragraphs", [])
        margin_px = payload.get("margin_px", 360)
        max_slots = payload.get("max_slots", 4)
        if (type(margin_px) not in (int, float) or not 0 <= margin_px <= 100_000
                or type(max_slots) is not int or not 1 <= max_slots <= 8
                or not isinstance(paragraphs, list)
                or not all(_valid_paragraph(p) for p in paragraphs)):
            self._json(400, {"error": "Invalid paragraph list, margin_px or max_slots"})
            return
        result = decision.analyze_article(
            paragraphs, margin_px=margin_px, max_slots=max_slots, nexus=_get_nexus()
        )
        for diagram in result["diagrams"]:
            _normalize_diagram(diagram)
        self._json(200, result)

    # ---------------- POST /api/stream-explain ----------------

    def _h_stream_explain(self, payload):
        term = payload.get("term", "")
        excerpt = payload.get("excerpt", "")
        if not isinstance(term, str) or not isinstance(excerpt, str):
            self._json(400, {"error": "Expected text term and excerpt"})
            return
        term = term.strip() or "Concept"
        excerpt = excerpt.strip()
        nexus = _get_nexus()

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
            minimum, maximum = ITEM_COUNTS[safe_kind]
            while len(padded) < minimum:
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
                inline, us, _ = _compile_svg(safe_kind, term, padded[:maximum], meta=meta)
                return inline, us
            except Exception:
                return "", 0.0

        buf = ""
        frame_sent = False
        emitted_items = 0
        usage = {}
        model_used = "auto"

        try:
            with nexus.stream(req) as read_chunk:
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
                    if not raw_chunk:
                        break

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
        except Exception:
            traceback.print_exc()
            try:
                emit("error", {"error": "Diagram generation failed"})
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
        transcript = payload.get("transcript")
        active_paragraph = payload.get("active_paragraph", {})
        existing_diagrams = payload.get("existing_diagrams", [])
        if (not isinstance(transcript, str) or not transcript.strip()
                or not _valid_paragraph(active_paragraph)
                or not isinstance(existing_diagrams, list)
                or not all(isinstance(d, dict) for d in existing_diagrams)):
            self._json(400, {"error": "Invalid voice payload"})
            return
        result = decision.voice_resolve(
            transcript, active_paragraph, existing_diagrams=existing_diagrams, get_nexus=_get_nexus
        )
        if isinstance(result.get("diagram"), dict):
            _normalize_diagram(result["diagram"])
        self._json(200, result)

    # ---------------- POST /api/race ----------------

    def _h_race(self, payload):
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
                    "model": "auto",
                    "reasoning_effort": "none",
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
                "model": resp.get("model", "auto"),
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

    def __init__(self, address, handler, *, extension_id=None, extension_token=None):
        if address[0] not in ("127.0.0.1", "localhost"):
            raise ValueError("Honeycomb only supports loopback binding")
        if bool(extension_id) != bool(extension_token):
            raise ValueError("Set both the extension ID and pairing token")
        if extension_id and not re.fullmatch(r"[a-p]{32}", extension_id):
            raise ValueError("Invalid Chrome extension ID")
        self.extension_origin = f"chrome-extension://{extension_id}" if extension_id else None
        self.extension_token = extension_token
        super().__init__(address, handler)
        port = self.server_address[1]
        self.allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            self.allowed_hosts.update(("127.0.0.1", "localhost"))


def _valid_paragraph(paragraph):
    return (
        isinstance(paragraph, dict)
        and isinstance(paragraph.get("text", ""), str)
        and type(paragraph.get("id")) in (str, int, type(None))
        and all(type(paragraph.get(key, 0)) in (int, float)
                and -1e9 <= paragraph.get(key, 0) <= 1e9
                for key in ("top", "height"))
    )


def main():
    ap = argparse.ArgumentParser(description="Honeycomb Marginalia Reader backend")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    try:
        httpd = HoneycombServer(
            (args.host, args.port), Handler,
            extension_id=os.environ.get("HONEYCOMB_EXTENSION_ID"),
            extension_token=os.environ.get("HONEYCOMB_EXTENSION_TOKEN"),
        )
    except ValueError as exc:
        ap.error(str(exc))
    print(
        f"[honeycomb] serving http://{args.host}:{args.port} "
        "(model='auto', decision=loaded)",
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
