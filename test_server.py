"""Offline regression tests for server.py (no live capture, no live API calls).

Run: python3 -m unittest test_server -v
"""
import http.client
import json
import os
import queue
import threading
import time
import unittest

import server

EXT_ID = "abcdefghijklmnopabcdefghijklmnop"


class _FakeResp:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.status = 200

    def read(self, _n=-1):
        return self._chunks.pop(0) if self._chunks else b""


class _FakeConn:
    closed = False

    def close(self):
        self.closed = True


class _FakeSock:
    def __init__(self):
        self.timeouts = []

    def settimeout(self, timeout):
        self.timeouts.append(timeout)


class _FakeWarmConn:
    def __init__(self, fail=False):
        self.timeout = None
        self.sock = None
        self.fail = fail
        self.connect_calls = 0
        self.closed = False

    def connect(self):
        self.connect_calls += 1
        if self.fail:
            raise OSError("upstream unreachable")
        self.sock = _FakeSock()

    def close(self):
        self.closed = True
        self.sock = None


class _FakeWarmNexus:
    """Duck-typed RichNexus stand-in: counts connections, never sends bytes."""

    def __init__(self, fail=False):
        self._pool = queue.LifoQueue(maxsize=16)
        self._timeout = 25
        self.fail = fail
        self.conns = []
        self.new_conn_calls = 0

    def _new_conn(self):
        self.new_conn_calls += 1
        conn = _FakeWarmConn(fail=self.fail)
        self.conns.append(conn)
        return conn


class _FakeSwarm:
    """Records calls instead of capturing or calling any model."""

    class _Store:
        def __init__(self):
            self.items = {}

        def put(self, **kw):
            sid = f"snap-{len(self.items) + 1}"
            self.items[sid] = kw
            return sid

        def get(self, sid):
            return self.items.get(sid)

    def __init__(self):
        self._store = self._Store()
        self.calls = []

    def get_snapshot_store(self):
        return self._store

    def capture_local_macos_screen(self, **kw):
        self.calls.append(("capture", kw))
        return {"image_b64": "ZmFrZQ==", "mime": "image/png", "width": 10, "height": 10}

    def stream_screen_swarm(self, emit, **kw):
        self.calls.append(("screen", kw))
        emit("card", {"index": 0, "label": "Fake"})

    def stream_region_swarm(self, emit, **kw):
        self.calls.append(("region", kw))
        emit("card", {"index": 0, "label": "Fake"})

    def stream_autopilot_step(self, emit, **kw):
        self.calls.append(("autopilot", kw))
        emit("step", {"index": 0})

    def stream_deepen_swarm(self, emit, **kw):
        self.calls.append(("deepen", kw))
        emit("card", {"index": 0})


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.swarm = _FakeSwarm()
        self._orig = {
            "decision": server._DECISION_MOD,
            "swarm": server._SWARM_MOD,
            "key": server._API_KEY,
            "stream": server._fireworks_stream,
            "max_body": server.MAX_BODY_BYTES,
            "fn_decision": server._get_decision,
            "fn_swarm": server._get_swarm,
            "fn_key": server._load_key,
            "fn_nexus": server._get_nexus,
            "warmer": server._CONNECTION_WARMER,
            "warm_env": os.environ.get("HONEYCOMB_WARM_CONNECTION"),
            "offline_env": os.environ.get("HONEYCOMB_CANVAS_OFFLINE"),
        }
        server._get_decision = lambda: None
        server._get_swarm = lambda: self.swarm
        server._load_key = lambda: "fake-key"
        self.httpd = server.HoneycombServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.httpd.allowed_port = self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server._DECISION_MOD = self._orig["decision"]
        server._SWARM_MOD = self._orig["swarm"]
        server._API_KEY = self._orig["key"]
        server._fireworks_stream = self._orig["stream"]
        server.MAX_BODY_BYTES = self._orig["max_body"]
        server._get_decision = self._orig["fn_decision"]
        server._get_swarm = self._orig["fn_swarm"]
        server._load_key = self._orig["fn_key"]
        server._get_nexus = self._orig["fn_nexus"]
        server._CONNECTION_WARMER = self._orig["warmer"]
        for env_key, orig_key in (
            ("HONEYCOMB_WARM_CONNECTION", "warm_env"),
            ("HONEYCOMB_CANVAS_OFFLINE", "offline_env"),
        ):
            val = self._orig[orig_key]
            if val is None:
                os.environ.pop(env_key, None)
            else:
                os.environ[env_key] = val

    # ---------- helpers ----------
    def _req(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        h = dict(headers or {})
        h.setdefault("Host", host or f"127.0.0.1:{self.port}")
        data = None
        if body is not None:
            if isinstance(body, (dict, list)):
                data = json.dumps(body).encode()
            elif isinstance(body, str):
                data = body.encode()
            else:
                data = body
            h.setdefault("Content-Type", "application/json")
            h.setdefault("Content-Length", str(len(data)))
        conn.request(method, path, body=data, headers=h)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp, raw

    def _sse(self, raw):
        # http.client already de-chunks the Transfer-Encoding body.
        events = []
        for frame in raw.decode().split("\n\n"):
            if not frame.strip():
                continue
            ev, data = None, None
            for line in frame.splitlines():
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    data = json.loads(line[6:])
            events.append((ev, data))
        return events

    # ---------- origin / host ----------
    def test_unit_trusted_origin(self):
        self.assertTrue(server._is_trusted_origin("http://127.0.0.1:8765", 8765))
        self.assertTrue(server._is_trusted_origin("http://localhost:8765", 8765))
        self.assertTrue(server._is_trusted_origin("http://[::1]:8765", 8765))
        self.assertFalse(server._is_trusted_origin("http://127.0.0.1:9999", 8765))
        self.assertFalse(server._is_trusted_origin("https://127.0.0.1:8765", 8765))
        self.assertFalse(server._is_trusted_origin("http://evil.example", 8765))
        self.assertFalse(server._is_trusted_origin("null", 8765))
        self.assertFalse(server._is_trusted_origin("", 8765))
        self.assertFalse(server._is_trusted_origin("http://127.0.0.1:8765@evil.example", 8765))
        self.assertTrue(server._is_trusted_origin(f"chrome-extension://{EXT_ID}", 8765))
        self.assertFalse(server._is_trusted_origin("chrome-extension://notanid", 8765))
        self.assertFalse(server._is_trusted_origin(f"chrome-extension://{EXT_ID}", 8765, screen=True))

    def test_unit_pinned_extension(self):
        import os
        old = os.environ.get("HONEYCOMB_EXTENSION_IDS")
        os.environ["HONEYCOMB_EXTENSION_IDS"] = EXT_ID.upper()
        try:
            self.assertTrue(server._is_trusted_origin(f"chrome-extension://{EXT_ID}", 8765))
            self.assertTrue(server._is_trusted_origin(f"chrome-extension://{EXT_ID}", 8765, screen=True))
            self.assertFalse(server._is_trusted_origin(
                "chrome-extension://" + "b" * 32, 8765, screen=True))
        finally:
            if old is None:
                os.environ.pop("HONEYCOMB_EXTENSION_IDS", None)
            else:
                os.environ["HONEYCOMB_EXTENSION_IDS"] = old

    def test_unit_host_header(self):
        self.assertTrue(server._is_allowed_host_header(f"127.0.0.1:{self.port}"))
        self.assertTrue(server._is_allowed_host_header("[::1]:8765"))
        self.assertTrue(server._is_allowed_host_header(None))
        self.assertFalse(server._is_allowed_host_header("evil.example:8765"))
        self.assertFalse(server._is_allowed_host_header("127.0.0.1.evil.example"))
        self.assertFalse(server._is_allowed_host_header("127.0.0.1:abc"))

    def test_health_advertises_lesson_expression_vocabulary_under_v2(self):
        # The v2 capability surface (sin/cos/sqrt + pi) is advertised only
        # when the canvas_v2 rollout switch is on; old clients see nothing new.
        old = os.environ.get("HONEYCOMB_CANVAS_V2")
        try:
            os.environ.pop("HONEYCOMB_CANVAS_V2", None)
            os.environ.pop("HONEYCOMB_CANVAS_OFFLINE", None)
            _, raw = self._req("GET", "/api/health")
            health = json.loads(raw)
            self.assertNotIn("canvas_v2", health)
            self.assertNotIn("lesson_expr_funcs", health)
            os.environ["HONEYCOMB_CANVAS_V2"] = "1"
            _, raw = self._req("GET", "/api/health")
            health = json.loads(raw)
            self.assertTrue(health["canvas_v2"])
            self.assertEqual(health["lesson_expr_funcs"],
                             ["abs", "ceil", "cos", "floor", "max", "min", "round", "sin", "sqrt"])
            self.assertEqual(health["lesson_expr_consts"], ["pi"])
        finally:
            if old is None:
                os.environ.pop("HONEYCOMB_CANVAS_V2", None)
            else:
                os.environ["HONEYCOMB_CANVAS_V2"] = old

    def test_http_origin_and_host_enforcement(self):
        # No Origin (Swift URLSession / curl) is accepted.
        r, _ = self._req("GET", "/api/health")
        self.assertEqual(r.status, 200)
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        # Trusted loopback origin gets CORS headers.
        origin = f"http://127.0.0.1:{self.port}"
        r, _ = self._req("GET", "/api/health", headers={"Origin": origin})
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
        # Untrusted origin rejected on POST; no CORS grant.
        r, _ = self._req("POST", "/api/voice", {"transcript": "next"},
                         headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status, 403)
        self.assertIsNone(r.getheader("Access-Control-Allow-Origin"))
        # Other local port rejected.
        r, _ = self._req("POST", "/api/voice", {"transcript": "next"},
                         headers={"Origin": "http://127.0.0.1:1"})
        self.assertEqual(r.status, 403)
        # DNS-rebinding Host rejected.
        r, _ = self._req("GET", "/api/health", host="evil.example")
        self.assertEqual(r.status, 403)
        # Preflight from trusted origin OK; from untrusted rejected.
        r, _ = self._req("OPTIONS", "/api/voice", headers={"Origin": origin})
        self.assertEqual(r.status, 204)
        self.assertEqual(r.getheader("Access-Control-Allow-Origin"), origin)
        r, _ = self._req("OPTIONS", "/api/voice", headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status, 403)

    # ---------- JSON / framing ----------
    def test_json_validation(self):
        r, raw = self._req("POST", "/api/voice", "{not json")
        self.assertEqual(r.status, 400)
        r, raw = self._req("POST", "/api/voice", "[1,2]")
        self.assertEqual(r.status, 400)
        r, raw = self._req("POST", "/api/voice", {"transcript": ""})
        self.assertEqual(r.status, 400)
        r, raw = self._req("POST", "/api/voice", {"transcript": "next"})
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(raw)["command"], "next")
        self.assertEqual(r.getheader("Cache-Control"), "no-store")
        r, _ = self._req("POST", "/api/nope", {"a": 1})
        self.assertEqual(r.status, 404)
        # Oversized body -> 413 without consuming.
        server.MAX_BODY_BYTES = 16
        r, _ = self._req("POST", "/api/voice", {"transcript": "x" * 100})
        self.assertEqual(r.status, 413)
        # Chunked bodies rejected.
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.putrequest("POST", "/api/voice")
        conn.putheader("Transfer-Encoding", "chunked")
        conn.putheader("Content-Type", "application/json")
        conn.endheaders()
        conn.send(b"2\r\n{}\r\n0\r\n\r\n")
        resp = conn.getresponse()
        self.assertEqual(resp.status, 411)
        resp.read()
        conn.close()

    # ---------- SSE ----------
    def test_stream_explain_sse(self):
        plan = {
            "kind": "FLOW", "theme": "general", "subtitle": "Fake flow",
            "items": [
                {"label": "A", "body": "one", "icon": "spark", "stat": "1"},
                {"label": "B", "body": "two", "icon": "spark", "stat": "2"},
                {"label": "C", "body": "three", "icon": "spark", "stat": "3"},
            ],
        }
        text = json.dumps(plan)
        chunks = []
        for i in range(0, len(text), 40):
            ev = {"model": "auto", "choices": [{"delta": {"content": text[i:i + 40]}}]}
            chunks.append(("data: " + json.dumps(ev) + "\n").encode())
        chunks.append(b'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":7,"total_tokens":12}}\n')
        chunks.append(b"data: [DONE]\n")
        server._fireworks_stream = lambda payload, api_key, timeout=90: (_FakeConn(), _FakeResp(chunks))

        r, raw = self._req("POST", "/api/stream-explain", {"term": "Heat pump", "excerpt": "x"})
        self.assertEqual(r.status, 200)
        self.assertTrue(r.getheader("Content-Type").startswith("text/event-stream"))
        events = self._sse(raw)
        names = [e[0] for e in events]
        self.assertIn("frame", names)
        self.assertEqual(names.count("item"), 3)
        self.assertEqual(names[-1], "done")
        done = events[-1][1]
        self.assertEqual(done["total_tokens"], 12)
        self.assertEqual(done["model_requested"], server.inference.MODEL)
        self.assertIn("<svg", done["svg"])

    def test_stream_explain_upstream_error_emits_error_event(self):
        def boom(*_a, **_k):
            raise RuntimeError("offline")
        server._fireworks_stream = boom
        r, raw = self._req("POST", "/api/stream-explain", {"term": "X"})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        self.assertEqual(events[-1][0], "error")

    # ---------- screen privacy ----------
    def test_screen_endpoints_privacy(self):
        screen_paths = [
            ("/api/screen-snapshot", {"image_b64": "ZmFrZQ=="}),
            ("/api/capture-local-screen", {}),
            ("/api/swarm-screen", {"ocr_blocks": [{"text": "hi"}]}),
            ("/api/swarm-region", {"crop_b64": "ZmFrZQ=="}),
            ("/api/swarm-autopilot", {"ocr_blocks": [{"text": "hi"}]}),
        ]
        untrusted_origins = [
            "http://evil.example",
            "null",
            f"chrome-extension://{EXT_ID}",  # extension not pinned -> no screen access
            "chrome-extension://bad",
        ]
        for path, body in screen_paths:
            for origin in untrusted_origins:
                r, _ = self._req("POST", path, body, headers={"Origin": origin})
                self.assertEqual(r.status, 403, f"{path} from {origin}")
            r, _ = self._req("POST", path, body, host="evil.example")
            self.assertEqual(r.status, 403, f"{path} bad host")
        # Nothing captured/stored while blocked.
        self.assertEqual(self.swarm.calls, [])
        self.assertEqual(self.swarm.get_snapshot_store().items, {})

        # Native client (Swift URLSession: no Origin) is allowed to store a snapshot.
        r, raw = self._req("POST", "/api/screen-snapshot",
                           {"image_b64": "ZmFrZQ==", "mime": "text/html",
                            "ocr_blocks": "not-a-list"})
        self.assertEqual(r.status, 200)
        out = json.loads(raw)
        self.assertEqual(out["ocr_count"], 0)
        stored = self.swarm.get_snapshot_store().get(out["snapshot_id"])
        self.assertEqual(stored["mime"], "image/jpeg")  # unsafe mime coerced

        # Trusted loopback page (overlay.html served by this server) may call screen endpoints.
        origin = f"http://127.0.0.1:{self.port}"
        r, raw = self._req("POST", "/api/capture-local-screen", {}, headers={"Origin": origin})
        self.assertEqual(r.status, 200)
        self.assertEqual(len(self.swarm.calls), 1)

        # SSE screen endpoint streams events.
        r, raw = self._req("POST", "/api/swarm-screen",
                           {"ocr_blocks": [{"text": "hi"}]}, headers={"Origin": origin})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        self.assertEqual(events, [("card", {"index": 0, "label": "Fake"})])

        # Pinned extension id unlocks screen endpoints.
        import os
        old = os.environ.get("HONEYCOMB_EXTENSION_IDS")
        os.environ["HONEYCOMB_EXTENSION_IDS"] = EXT_ID
        try:
            r, _ = self._req("POST", "/api/screen-snapshot", {"image_b64": "ZmFrZQ=="},
                             headers={"Origin": f"chrome-extension://{EXT_ID}"})
            self.assertEqual(r.status, 200)
        finally:
            if old is None:
                os.environ.pop("HONEYCOMB_EXTENSION_IDS", None)
            else:
                os.environ["HONEYCOMB_EXTENSION_IDS"] = old

    def test_extension_origin_allowed_on_non_screen_endpoints(self):
        r, raw = self._req("POST", "/api/voice", {"transcript": "next"},
                           headers={"Origin": f"chrome-extension://{EXT_ID}"})
        self.assertEqual(r.status, 200)
        self.assertEqual(r.getheader("Access-Control-Allow-Origin"),
                         f"chrome-extension://{EXT_ID}")

    # ---------- planner intent fields (why_here / hero_step) ----------

    def _stream_plan(self, plan, **request_fields):
        text = json.dumps(plan)
        chunks = []
        for i in range(0, len(text), 40):
            ev = {"model": "auto", "choices": [{"delta": {"content": text[i:i + 40]}}]}
            chunks.append(("data: " + json.dumps(ev) + "\n").encode())
        chunks.append(b'data: {"choices":[],"usage":{"prompt_tokens":5,"completion_tokens":7,"total_tokens":12}}\n')
        chunks.append(b"data: [DONE]\n")
        server._fireworks_stream = lambda payload, api_key, timeout=90: (_FakeConn(), _FakeResp(chunks))
        body = {"term": "Heat pump", "excerpt": "x"}
        body.update(request_fields)
        r, raw = self._req("POST", "/api/stream-explain", body)
        self.assertEqual(r.status, 200)
        return self._sse(raw)

    def test_stream_explain_chartable_table_validates_as_curve(self):
        table = {
            "title": "Quarterly results",
            "header": ["Quarter", "Revenue", "Cost"],
            "rows": [
                ["Q1", "120", "80"], ["Q2", "135", "86"],
                ["Q3", "150", "92"], ["Q4", "168", "97"],
            ],
        }
        three_items = [
            {"label": "A", "body": "one", "icon": "spark", "stat": "1"},
            {"label": "B", "body": "two", "icon": "spark", "stat": "2"},
            {"label": "C", "body": "three", "icon": "spark", "stat": "3"},
        ]
        plan = {"kind": "COMPARE", "theme": "general", "subtitle": "Table trend", "items": three_items}
        events = self._stream_plan(plan, table=table)
        done = events[-1][1]
        self.assertEqual(done["kind"], "CURVE")
        self.assertIn("Revenue", done["svg"])
        self.assertNotIn("f(x)", done["svg"])

        plan = {"kind": "COMPARE", "theme": "general", "subtitle": "Table trend", "items": three_items[:2]}
        events = self._stream_plan(plan, table=table)
        self.assertEqual(events[-1][0], "error")

    def test_stream_explain_passes_why_here_hero_step(self):
        plan = {
            "kind": "CYCLE", "theme": "thermal", "subtitle": "Heat moves in a loop",
            "why_here": "heat moves through a closed loop, not a flame",
            "hero_step": 2,
            "items": [
                {"label": "A", "body": "one", "icon": "spark", "stat": "1"},
                {"label": "B", "body": "two", "icon": "spark", "stat": "2"},
                {"label": "C", "body": "three", "icon": "spark", "stat": "3"},
            ],
        }
        events = self._stream_plan(plan)
        done = events[-1][1]
        self.assertEqual(done["why_here"], "heat moves through a closed loop, not a flame")
        self.assertEqual(done["hero_step"], 2)
        self.assertEqual(done["reason"], "heat moves through a closed loop, not a flame")
        self.assertEqual(done["meta"]["why_here"], done["why_here"])
        self.assertEqual(done["meta"]["hero_step"], 2)
        frame = next(p for n, p in events if n == "frame")
        self.assertIn("why_here", frame)
        self.assertIn("hero_step", frame)
        item = next(p for n, p in events if n == "item")
        self.assertEqual(item["hero_step"], 2)

    def test_stream_explain_backcompat_without_intent_fields(self):
        plan = {
            "kind": "FLOW", "theme": "general", "subtitle": "Fake flow",
            "items": [
                {"label": "A", "body": "one", "icon": "spark", "stat": "1"},
                {"label": "B", "body": "two", "icon": "spark", "stat": "2"},
                {"label": "C", "body": "three", "icon": "spark", "stat": "3"},
            ],
        }
        events = self._stream_plan(plan)
        done = events[-1][1]
        self.assertEqual(done["why_here"], "")
        self.assertEqual(done["hero_step"], 0)
        self.assertEqual(done["reason"], "Follows Heat pump step by step")

    def test_fallback_analyze_page_surfaces_reason_why_here_hero_step(self):
        import rich_nexus as rn

        class _FakeNexus:
            def plan_topic(self, term, excerpt, expected_kind=None, enforce_kind=None):
                plan = rn.validate_rich_plan({
                    "kind": "CYCLE", "theme": "thermal",
                    "subtitle": "Refrigerant loops between coils",
                    "why_here": "heat moves through a closed loop, not a flame",
                    "hero_step": 1,
                    "items": [
                        {"label": "Compress", "body": "a", "icon": "motor", "stat": "1"},
                        {"label": "Condense", "body": "b", "icon": "heat", "stat": "2"},
                        {"label": "Expand", "body": "c", "icon": "cold", "stat": "3"},
                    ],
                    "modes": [], "gauges": [],
                })
                return {"term": term, "excerpt": excerpt, "ok": True, "model": "auto",
                        "prompt_tokens": 1, "completion_tokens": 2, **plan}

        orig = server._get_nexus
        server._get_nexus = lambda: _FakeNexus()
        try:
            result = server._fallback_analyze_page(
                [{"id": "p-1", "text": "A heat pump moves heat through a refrigerant loop with a valve and coil " * 2,
                  "top": 120}],
                360, 1,
            )
        finally:
            server._get_nexus = orig
        self.assertEqual(len(result["diagrams"]), 1)
        diag = result["diagrams"][0]
        self.assertEqual(diag["why_here"], "heat moves through a closed loop, not a flame")
        self.assertEqual(diag["hero_step"], 1)
        self.assertEqual(diag["reason"], diag["why_here"])
        self.assertEqual(diag["meta"]["hero_step"], 1)

    def test_normalize_diagram_backfills_intent_fields_and_reason_fallback(self):
        d = server._normalize_diagram({
            "svg": "<svg xmlns='http://www.w3.org/2000/svg'></svg>",
            "meta": {"why_here": "loop not flame", "hero_step": 2},
        })
        self.assertEqual(d["why_here"], "loop not flame")
        self.assertEqual(d["hero_step"], 2)

        d2 = server._normalize_diagram({"svg": "<svg></svg>"})
        self.assertEqual(d2["why_here"], "")
        self.assertEqual(d2["hero_step"], 0)

        self.assertEqual(server._diagram_reason({}, "Heat pump", "CYCLE"),
                         "Traces the repeating loop behind Heat pump")
        self.assertEqual(server._diagram_reason({"why_here": "custom"}, "T", "FLOW"), "custom")
        self.assertLessEqual(len(server._diagram_reason({"why_here": "x" * 200}, "T", "FLOW")), 80)

    # ---------- Ask Honeycomb (one question -> one visual) ----------

    def test_ask_page_and_static_assets_served(self):
        r, raw = self._req("GET", "/ask")
        self.assertEqual(r.status, 200)
        self.assertIn("text/html", r.getheader("Content-Type", ""))
        self.assertIn(b"reader", raw.lower()[:4000] + raw[-4000:])
        r, raw = self._req("GET", "/ask.js")
        self.assertEqual(r.status, 200)
        self.assertIn("javascript", r.getheader("Content-Type", ""))
        r, raw = self._req("GET", "/ask.css")
        self.assertEqual(r.status, 200)
        self.assertIn("text/css", r.getheader("Content-Type", ""))
        r, raw = self._req("GET", "/api/health")
        self.assertIn("/api/ask", json.loads(raw)["endpoints"])
        self.assertIn("/ask", json.loads(raw)["endpoints"])

    def test_api_ask_returns_single_grounded_object(self):
        body = {
            "request_id": 3,
            "question": "How can a heat pump pull heat out of freezing air?",
            "active_paragraph_id": "p-1",
            "paragraphs": [
                {"id": "p-0", "text": "Most of the machinery in a modern kitchen is invisible."},
                {"id": "p-1", "text": "A heat pump is a reversible thermal loop. In heating mode, cold liquid refrigerant evaporates in the outdoor coil, absorbing ambient heat even in winter. Flip the valve to cooling mode in summer."},
            ],
            "local_only": True,
        }
        r, raw = self._req("POST", "/api/ask", body)
        self.assertEqual(r.status, 200)
        data = json.loads(raw)
        self.assertEqual(data["action"], "show")
        self.assertEqual(data["object"]["type"], "diagram")
        self.assertEqual(data["object"]["kind"], "CYCLE")
        self.assertIn("svg_inline", data["object"])
        self.assertNotIn("objects", data)

    def test_api_ask_validation_and_control(self):
        r, _ = self._req("POST", "/api/ask", {"question": "   "})
        self.assertEqual(r.status, 400)
        r, raw = self._req("POST", "/api/ask", {"question": "flip to cooling", "local_only": True})
        self.assertEqual(r.status, 200)
        data = json.loads(raw)
        self.assertEqual((data["action"], data["command"]), ("control", "cooling"))
        r, raw = self._req("POST", "/api/ask", {
            "question": "What is the capital of France?",
            "paragraphs": [{"id": "p-0", "text": "A heat pump moves heat around a refrigerant loop."}],
            "local_only": True,
        })
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(raw)["action"], "no_match")
        r, _ = self._req("POST", "/api/ask", {"question": "x" * 900, "local_only": True})
        self.assertEqual(r.status, 200)

    # ---------- Warm one connection experiment ----------

    def test_warm_connection_off_by_default(self):
        nexus = _FakeWarmNexus()
        server._get_nexus = lambda: nexus
        r, raw = self._req("POST", "/api/lesson/warm", {})
        self.assertEqual(r.status, 200)
        data = json.loads(raw)
        self.assertFalse(data["warmed"])
        self.assertEqual(data["status"], "disabled")
        # No client touched, no socket opened, pool untouched.
        self.assertEqual(nexus.new_conn_calls, 0)
        self.assertTrue(nexus._pool.empty())
        _, health_raw = self._req("GET", "/api/health")
        self.assertNotIn("warm_connection", json.loads(health_raw))

    def test_warm_connection_opens_one_when_enabled(self):
        os.environ["HONEYCOMB_WARM_CONNECTION"] = "1"
        nexus = _FakeWarmNexus()
        server._get_nexus = lambda: nexus
        server._CONNECTION_WARMER = server._ConnectionWarmer(idle_timeout=5.0)
        r, raw = self._req("POST", "/api/lesson/warm", {})
        self.assertEqual(r.status, 200)
        data = json.loads(raw)
        self.assertTrue(data["warmed"])
        self.assertEqual(data["status"], "warmed")
        self.assertEqual(nexus.new_conn_calls, 1)
        self.assertEqual(nexus._pool.qsize(), 1)
        conn = nexus._pool.get_nowait()
        self.assertEqual(conn.connect_calls, 1)
        # Handshake timeout restored to the nexus request timeout.
        self.assertEqual(conn.timeout, nexus._timeout)
        self.assertEqual(conn.sock.timeouts, [nexus._timeout])
        nexus._pool.put_nowait(conn)
        # A second Circle open reuses the warm connection.
        r, raw = self._req("POST", "/api/lesson/warm", {})
        data = json.loads(raw)
        self.assertEqual(data["status"], "already_warm")
        self.assertTrue(data["warmed"])
        self.assertEqual(nexus.new_conn_calls, 1)
        self.assertEqual(nexus._pool.qsize(), 1)
        _, health_raw = self._req("GET", "/api/health")
        self.assertTrue(json.loads(health_raw)["warm_connection"])

    def test_warm_connection_skipped_in_offline_mode(self):
        os.environ["HONEYCOMB_WARM_CONNECTION"] = "1"
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        nexus = _FakeWarmNexus()
        server._get_nexus = lambda: nexus
        server._CONNECTION_WARMER = server._ConnectionWarmer(idle_timeout=5.0)
        r, raw = self._req("POST", "/api/lesson/warm", {})
        self.assertEqual(r.status, 200)
        data = json.loads(raw)
        self.assertFalse(data["warmed"])
        self.assertEqual(data["status"], "offline")
        self.assertEqual(nexus.new_conn_calls, 0)
        self.assertTrue(nexus._pool.empty())

    def test_warm_connection_failure_does_not_fail_first_request(self):
        os.environ["HONEYCOMB_WARM_CONNECTION"] = "1"
        nexus = _FakeWarmNexus(fail=True)
        server._get_nexus = lambda: nexus
        server._CONNECTION_WARMER = server._ConnectionWarmer(idle_timeout=5.0)
        r, raw = self._req("POST", "/api/lesson/warm", {})
        self.assertEqual(r.status, 200)
        data = json.loads(raw)
        self.assertFalse(data["warmed"])
        self.assertEqual(data["status"], "failed")
        # The failed socket was closed and never entered the pool.
        self.assertTrue(nexus._pool.empty())
        self.assertTrue(all(c.closed for c in nexus.conns))
        # Server stays healthy and a later warm still works.
        r, _ = self._req("GET", "/api/health")
        self.assertEqual(r.status, 200)

    def test_warm_connection_dead_socket_falls_back_to_cold(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from rich_nexus import ProviderAttemptGuard, RichNexus

        hits = []

        class _Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                self.rfile.read(length)
                hits.append(self.path)
                body = (
                    b'data: {"choices":[{"delta":{"content":"ok"}}]}\n\n'
                    b"data: [DONE]\n\n"
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        upstream = ThreadingHTTPServer(("127.0.0.1", 0), _Upstream)
        uthread = threading.Thread(target=upstream.serve_forever, daemon=True)
        uthread.start()
        try:
            os.environ["HONEYCOMB_WARM_CONNECTION"] = "1"
            nexus = RichNexus(
                "fake-key", timeout=5, pool_size=4,
                attempt_guard=ProviderAttemptGuard(0),
            )
            new_conn_calls = []

            def _new_conn():
                new_conn_calls.append(1)
                return http.client.HTTPConnection(
                    "127.0.0.1", upstream.server_address[1], timeout=5
                )

            nexus._new_conn = _new_conn
            server._get_nexus = lambda: nexus
            server._CONNECTION_WARMER = server._ConnectionWarmer(idle_timeout=5.0)

            r, raw = self._req("POST", "/api/lesson/warm", {})
            self.assertEqual(json.loads(raw)["status"], "warmed")
            # Connection establishment only: no request bytes reached upstream.
            self.assertEqual(hits, [])

            # Kill the warmed socket before the first real lesson request.
            conn = nexus._pool.get_nowait()
            conn.sock.close()
            nexus._pool.put_nowait(conn)

            records = list(nexus.stream_post(b'{"stream": true}'))
            self.assertIn("ok", "".join(records))
            self.assertEqual(len(hits), 1)
            # One connect for the warm socket, then a cold fallback connection.
            self.assertEqual(len(new_conn_calls), 2)
        finally:
            upstream.shutdown()
            upstream.server_close()
            uthread.join(timeout=2)

    def test_warm_connection_idle_expiry_closes_unused_socket(self):
        os.environ["HONEYCOMB_WARM_CONNECTION"] = "1"
        nexus = _FakeWarmNexus()
        server._get_nexus = lambda: nexus
        warmer = server._ConnectionWarmer(idle_timeout=0.05)
        server._CONNECTION_WARMER = warmer
        r, raw = self._req("POST", "/api/lesson/warm", {})
        self.assertEqual(json.loads(raw)["status"], "warmed")
        conn = nexus.conns[0]
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline and not conn.closed:
            time.sleep(0.01)
        self.assertTrue(conn.closed)
        self.assertTrue(nexus._pool.empty())
        self.assertEqual(warmer.status, "expired")

    # ---------- Lesson elements & illustration endpoint ----------

    def test_health_advertises_lesson_elements_and_image_gen_status(self):
        from unittest import mock
        import image_gen
        import lesson_contract

        old_v2 = os.environ.get("HONEYCOMB_CANVAS_V2")
        try:
            os.environ["HONEYCOMB_CANVAS_V2"] = "1"
            os.environ.pop("HONEYCOMB_CANVAS_OFFLINE", None)
            with mock.patch.object(image_gen, "is_configured", return_value=True), \
                    mock.patch.object(image_gen, "provider_name", return_value="modal"):
                _, raw = self._req("GET", "/api/health")
            health = json.loads(raw)
            self.assertEqual(health["lesson_elements"], list(lesson_contract.ELEMENT_KINDS))
            self.assertTrue(health["lesson_image_gen"])
            self.assertEqual(health["lesson_image_provider"], "modal")
            self.assertIn("/api/lesson/illustration", health["endpoints"])

            # Offline disables lesson_image_gen even when configured.
            os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
            with mock.patch.object(image_gen, "is_configured", return_value=True), \
                    mock.patch.object(image_gen, "provider_name", return_value="modal"):
                _, raw = self._req("GET", "/api/health")
            health_off = json.loads(raw)
            self.assertFalse(health_off["lesson_image_gen"])
            self.assertEqual(health_off["lesson_image_provider"], "modal")

            # Unconfigured reports False and "none".
            os.environ.pop("HONEYCOMB_CANVAS_OFFLINE", None)
            with mock.patch.object(image_gen, "is_configured", return_value=False), \
                    mock.patch.object(image_gen, "provider_name", return_value="none"):
                _, raw = self._req("GET", "/api/health")
            health_none = json.loads(raw)
            self.assertFalse(health_none["lesson_image_gen"])
            self.assertEqual(health_none["lesson_image_provider"], "none")
        finally:
            if old_v2 is None:
                os.environ.pop("HONEYCOMB_CANVAS_V2", None)
            else:
                os.environ["HONEYCOMB_CANVAS_V2"] = old_v2

    def test_lesson_illustration_endpoint_valid_and_errors(self):
        from unittest import mock
        import image_gen

        calls = []

        def fake_gen(prompt, *, style="editorial_ink", tone="light", aspect="4:3"):
            calls.append((prompt, style, tone, aspect))
            return {
                "ok": True,
                "data_url": "data:image/webp;base64,UklGRg==",
                "mime": "image/webp",
                "width": 768,
                "height": 432,
                "elapsed_ms": 150.2,
                "cached": True,
                "model": "FLUX.1-schnell",
            }

        # Untrusted origin and unpinned extension are blocked (loopback-guarded).
        for origin in ("http://evil.example", f"chrome-extension://{EXT_ID}"):
            r, _ = self._req(
                "POST", "/api/lesson/illustration",
                {"prompt": "Cutaway diagram of a volcano"},
                headers={"Origin": origin},
            )
            self.assertEqual(r.status, 403, origin)

        # Offline mode returns 503.
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        r, raw = self._req("POST", "/api/lesson/illustration", {"prompt": "Cutaway volcano"})
        self.assertEqual(r.status, 503)
        self.assertEqual(json.loads(raw), {"ok": False, "error": "offline mode"})
        os.environ.pop("HONEYCOMB_CANVAS_OFFLINE", None)

        # Validation failures return 400.
        for bad_body in (
            {},
            {"prompt": 123},
            {"prompt": "short"},
            {"prompt": "x" * 421},
            {"prompt": "Cutaway volcano", "style": "cubism"},
            {"prompt": "Cutaway volcano", "tone": "sepia"},
            {"prompt": "Cutaway volcano", "aspect": "21:9"},
        ):
            r, raw = self._req("POST", "/api/lesson/illustration", bad_body)
            self.assertEqual(r.status, 400, bad_body)
            self.assertFalse(json.loads(raw)["ok"])

        # Unconfigured returns 503.
        with mock.patch.object(image_gen, "is_configured", return_value=False):
            r, raw = self._req("POST", "/api/lesson/illustration", {"prompt": "Cutaway volcano"})
        self.assertEqual(r.status, 503)
        self.assertEqual(json.loads(raw), {"ok": False, "error": "image generation not configured"})

        # Valid request returns 200 with full metadata and defaults.
        origin = f"http://127.0.0.1:{self.port}"
        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration", side_effect=fake_gen):
            r, raw = self._req(
                "POST", "/api/lesson/illustration",
                {"prompt": "  Cutaway diagram of a volcano  "},
                headers={"Origin": origin},
            )
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(raw), {
            "ok": True,
            "data_url": "data:image/webp;base64,UklGRg==",
            "mime": "image/webp",
            "width": 768,
            "height": 432,
            "elapsed_ms": 150.2,
            "cached": True,
            "model": "FLUX.1-schnell",
        })
        self.assertEqual(calls, [("Cutaway diagram of a volcano", "editorial_ink", "light", "4:3")])

        # Upstream error returns 502.
        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration",
                                   return_value={"ok": False, "error": "http 500"}):
            r, raw = self._req(
                "POST", "/api/lesson/illustration",
                {"prompt": "Cutaway volcano", "style": "cutaway", "tone": "dark", "aspect": "16:9"},
            )
        self.assertEqual(r.status, 502)
        self.assertEqual(json.loads(raw), {"ok": False, "error": "http 500"})

    def test_lesson_handlers_sanitize_tone_passthrough(self):
        captured = []
        old_v2 = os.environ.get("HONEYCOMB_CANVAS_V2")
        orig_ls = server._get_lesson_stream
        orig_override = server._CANVAS_CLIENT_OVERRIDE

        class _FakeLS:
            @staticmethod
            def stream_lesson_canvas(ctx, emit, **kw):
                captured.append(dict(ctx.get("flags") or {}))
                emit("swarm_done", {"ok": True, "mode": "lesson", "quiet": True})
                return {"ok": True, "quiet": True}

        try:
            os.environ["HONEYCOMB_CANVAS_V2"] = "1"
            server._get_lesson_stream = lambda: _FakeLS
            server._CANVAS_CLIENT_OVERRIDE = object()

            blocks = [{"id": "o1", "text": "Volcano", "x": 0.2, "y": 0.3, "w": 0.2, "h": 0.05}]
            # Region with dark tone (mixed case)
            r, _ = self._req("POST", "/api/explain-region", {
                "canvas_v": 2, "request_id": "r-tone-1", "crop_b64": "ZmFrZQ==",
                "crop_rect": {"x": 0.1, "y": 0.2, "w": 0.5, "h": 0.5},
                "ocr_blocks": blocks, "tone": "DARK",
            })
            self.assertEqual(r.status, 200)
            # Screen with light tone
            r, _ = self._req("POST", "/api/explain-screen", {
                "canvas_v": 2, "request_id": "r-tone-2",
                "ocr_blocks": blocks, "question": "Explain this", "tone": "light",
            })
            self.assertEqual(r.status, 200)
            # Screen with invalid tone -> omitted
            r, _ = self._req("POST", "/api/explain-screen", {
                "canvas_v": 2, "request_id": "r-tone-3",
                "ocr_blocks": blocks, "question": "Explain this", "tone": "sepia",
            })
            self.assertEqual(r.status, 200)

            self.assertEqual(captured[0].get("tone"), "dark")
            self.assertEqual(captured[1].get("tone"), "light")
            self.assertNotIn("tone", captured[2])
        finally:
            server._get_lesson_stream = orig_ls
            server._CANVAS_CLIENT_OVERRIDE = orig_override
            server._CANVAS_REQUESTS.clear()
            if old_v2 is None:
                os.environ.pop("HONEYCOMB_CANVAS_V2", None)
            else:
                os.environ["HONEYCOMB_CANVAS_V2"] = old_v2


if __name__ == "__main__":
    unittest.main()
