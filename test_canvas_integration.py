"""Offline integration tests for the Intelligent Canvas rollout (worker G).

Drives the cache-race fixture through the real HTTP/SSE path with an injected
fake model client.  No live model, network, capture, or API key is used.

Run: python3 -m unittest -q test_canvas_integration
"""
import http.client
import json
import os
from pathlib import Path
import threading
import time
import unittest

import canvas_contract
import canvas_planner
import canvas_render
import server
import swarm_engine
import svg_lint

ROOT = Path(__file__).resolve().parent
FIXTURE = json.loads((ROOT / "fixtures" / "canvas" / "eval" / "cache-race.json").read_text())

SOURCE_BLOCKS = FIXTURE["source_blocks"]
QUESTION = FIXTURE["question"]
CROP_RECT = FIXTURE["selection"]
SOURCE_IDS = [b["id"] for b in SOURCE_BLOCKS]

# Teaching plan from docs/HONEYCOMB_INTELLIGENT_CANVAS.md for the cache example.
SCENE_PLAN = {
    "v": 1,
    "mode": "scene",
    "answer": "A pending fetch can put the old value back after invalidation.",
    "anchor": "o15",
    "basis": "illustration",
    "parts": [
        {"id": "a", "effect": "none", "op": "lane", "label": "Reader", "refs": [], "sources": ["o14"]},
        {"id": "b", "effect": "none", "op": "lane", "label": "Invalidator", "refs": [], "sources": ["o20"]},
        {"id": "read", "effect": "observe", "op": "event", "label": "Fetch begins", "refs": ["a"], "sources": ["o14"]},
        {"id": "drop", "effect": "clear", "op": "event", "label": "Delete entry", "refs": ["b"], "sources": ["o20"]},
        {"id": "write", "effect": "put_observed", "op": "event", "label": "Store old result", "refs": ["a"], "sources": ["o15"]},
        {"id": "play", "effect": "none", "op": "stepper", "label": "Step through", "refs": ["read", "drop", "write"], "sources": []},
        {"id": "order", "effect": "none", "op": "swap", "label": "Delete after write", "refs": ["drop", "write"], "sources": []},
    ],
}


class FakePlanClient:
    """Duck-typed canvas_planner client: streams fixed chunks, no network."""

    def __init__(self, payload=None, chunks=None, exc=None, return_dict=False):
        self.payload = payload
        self.chunks = chunks
        self.exc = exc
        self.return_dict = return_dict
        self.calls = 0
        self.messages = None

    def stream_json(self, messages, on_delta):
        self.calls += 1
        self.messages = messages
        if self.exc is not None:
            raise self.exc
        if self.return_dict:
            return self.payload
        text = self.payload if isinstance(self.payload, str) else json.dumps(self.payload)
        pieces = self.chunks
        if pieces is None:
            pieces = [text]
        elif isinstance(pieces, int):
            pieces = [text[i:i + pieces] for i in range(0, len(text), pieces)]
        for chunk in pieces:
            on_delta(chunk)
        return text


class FakeSwarm:
    """Snapshot store + legacy emitters + real swarm_engine.stream_canvas."""

    class _Store:
        def __init__(self):
            self.items = {}

        def put(self, **kw):
            sid = "snap-%d" % (len(self.items) + 1)
            self.items[sid] = kw
            return sid

        def get(self, sid):
            return self.items.get(sid)

    def __init__(self):
        self._store = self._Store()
        self.calls = []

    def get_snapshot_store(self):
        return self._store

    def stream_screen_swarm(self, emit, **kw):
        self.calls.append(("screen", kw))
        emit("card", {"index": 0, "label": "Fake"})

    def stream_region_swarm(self, emit, **kw):
        self.calls.append(("region", kw))
        emit("card", {"index": 0, "label": "Fake"})

    def stream_deepen_swarm(self, emit, **kw):
        self.calls.append(("deepen", kw))
        emit("card", {"index": 0})
        emit("swarm_done", {"wall_ms": 1.0, "total_agents": 1, "models_used": ["auto"]})

    def stream_autopilot_step(self, emit, **kw):
        self.calls.append(("autopilot", kw))
        emit("step", {"index": 0})

    def stream_canvas(self, context, emit, **kw):
        self.calls.append(("canvas", kw.get("request_id"), kw.get("scene_id")))
        return swarm_engine.stream_canvas(
            context,
            emit,
            client=kw.get("client"),
            request_id=kw.get("request_id"),
            scene_id=kw.get("scene_id"),
        )


class CanvasIntegrationTest(unittest.TestCase):
    def setUp(self):
        self._env_names = (
            "HONEYCOMB_SIMPLE_DOCK",
            "HONEYCOMB_CANVAS",
            "HONEYCOMB_CANVAS_OFFLINE",
            "HONEYCOMB_EXTENSION_IDS",
        )
        self._env = {k: os.environ.get(k) for k in self._env_names}
        for k in ("HONEYCOMB_SIMPLE_DOCK", "HONEYCOMB_CANVAS", "HONEYCOMB_CANVAS_OFFLINE"):
            os.environ.pop(k, None)

        self.swarm = FakeSwarm()
        self.client = None
        self._orig = {
            "decision": server._DECISION_MOD,
            "swarm": server._SWARM_MOD,
            "key": server._API_KEY,
            "fn_decision": server._get_decision,
            "fn_swarm": server._get_swarm,
            "fn_key": server._load_key,
            "fn_nexus": server._get_nexus,
            "client_override": server._CANVAS_CLIENT_OVERRIDE,
        }
        server._get_decision = lambda: None
        server._get_swarm = lambda: self.swarm
        server._load_key = lambda: "fake-key"

        def _no_nexus():
            raise AssertionError("live model/network call attempted in an offline test")

        server._get_nexus = _no_nexus
        server._CANVAS_CLIENT_OVERRIDE = None
        server._CANVAS_SESSIONS.clear()
        server._CANVAS_REQUESTS.clear()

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
        server._get_decision = self._orig["fn_decision"]
        server._get_swarm = self._orig["fn_swarm"]
        server._load_key = self._orig["fn_key"]
        server._get_nexus = self._orig["fn_nexus"]
        server._CANVAS_CLIENT_OVERRIDE = self._orig["client_override"]
        server._CANVAS_SESSIONS.clear()
        server._CANVAS_REQUESTS.clear()
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # ---------- helpers ----------
    def _set_flags(self, simple=None, canvas=None):
        if simple is None:
            os.environ.pop("HONEYCOMB_SIMPLE_DOCK", None)
        else:
            os.environ["HONEYCOMB_SIMPLE_DOCK"] = simple
        if canvas is None:
            os.environ.pop("HONEYCOMB_CANVAS", None)
        else:
            os.environ["HONEYCOMB_CANVAS"] = canvas

    def _req(self, method, path, body=None, headers=None, host=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = dict(headers or {})
        h.setdefault("Host", host or "127.0.0.1:%d" % self.port)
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

    def _origin(self):
        return "http://127.0.0.1:%d" % self.port

    def _sse(self, raw):
        events = []
        text = raw.decode()
        for frame in text.split("\n\n"):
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

    def _region_payload(self, request_id="r-cache-1", session_id="sess-cache", **extra):
        body = {
            "canvas_v": 1,
            "request_id": request_id,
            "session_id": session_id,
            "crop_b64": "ZmFrZQ==",
            "mime": "image/jpeg",
            "crop_rect": CROP_RECT,
            "ocr_text": " ".join(b["text"] for b in SOURCE_BLOCKS),
            "ocr_blocks": SOURCE_BLOCKS,
            "prompt": QUESTION,
            "has_user_ink": False,
        }
        body.update(extra)
        return body

    def _assert_canvas_sequence(self, events, request_id, final_mode=None, source_ids=None):
        self.assertTrue(events, "no SSE events")
        names = [e[0] for e in events]
        self.assertEqual(names[-1], "swarm_done")
        self.assertEqual(names.count("swarm_done"), 1)
        self.assertNotIn("quick_object", names)
        self.assertNotIn("diagram_card", names)
        self.assertNotIn("card", names)
        updates = [d for ev, d in events if ev == "scene_update"]
        self.assertGreaterEqual(len(updates), 2)
        self.assertEqual([u["rev"] for u in updates], list(range(1, len(updates) + 1)))
        self.assertEqual([u["final"] for u in updates].count(True), 1)
        self.assertTrue(updates[-1]["final"])
        self.assertFalse(any(u["final"] for u in updates[:-1]))
        # final scene_update is immediately followed by swarm_done (no events after)
        self.assertEqual(events[-2][0], "scene_update")
        self.assertTrue(events[-2][1]["final"])
        scene_ids = {u["scene_id"] for u in updates}
        self.assertEqual(len(scene_ids), 1)
        self.assertTrue(next(iter(scene_ids)))
        verified = final_mode == "scene" or updates[-1]["plan"].get("anchor") == "selection"
        for u in updates:
            self.assertEqual(u["v"], 1)
            self.assertEqual(u["request_id"], request_id)
            chk = canvas_contract.validate_scene_update(
                u, source_ids=source_ids if source_ids is not None else SOURCE_IDS, verified_crop=verified
            )
            self.assertTrue(chk["ok"], chk["errors"])
            if not u["final"]:
                pref = canvas_contract.validate_prefix(
                    u["plan"], source_ids=source_ids if source_ids is not None else SOURCE_IDS, verified_crop=verified
                )
                self.assertTrue(pref["ok"], pref["errors"])
        # Coalescing: consecutive non-final frames never repeat the same plan.
        sigs = [json.dumps(u["plan"], sort_keys=True) for u in updates if not u["final"]]
        for a, b in zip(sigs, sigs[1:]):
            self.assertNotEqual(a, b, "redundant non-final frame was not coalesced")
        done = events[-1][1]
        self.assertTrue(done.get("ok"))
        self.assertEqual(done.get("mode"), "canvas")
        self.assertEqual(done.get("request_id"), request_id)
        self.assertEqual(done.get("rev"), updates[-1]["rev"])
        self.assertEqual(done.get("scene_id"), updates[-1]["scene_id"])
        self.assertEqual(done.get("total_agents"), 1)
        return updates, done

    # ---------- 1. health flags ----------
    def test_health_flags_env_combinations(self):
        combos = [
            (None, None, False, False),
            ("1", None, True, False),
            (None, "1", False, True),
            ("1", "1", True, True),
        ]
        for simple, canvas, want_simple, want_canvas in combos:
            self._set_flags(simple, canvas)
            r, raw = self._req("GET", "/api/health")
            self.assertEqual(r.status, 200)
            data = json.loads(raw)
            self.assertEqual("simple_dock" in data, want_simple, (simple, canvas))
            self.assertEqual("canvas_v1" in data, want_canvas, (simple, canvas))
            if want_simple:
                self.assertIs(data["simple_dock"], True)
            if want_canvas:
                self.assertIs(data["canvas_v1"], True)
            self.assertEqual(data["model"], "auto")
            self.assertIn("/api/explain-region", data["endpoints"])
            self.assertIn("/api/explain-screen", data["endpoints"])
            # Legacy aliases stay advertised for older clients.
            self.assertIn("/api/swarm-region", data["endpoints"])
            self.assertIn("/api/swarm-screen", data["endpoints"])
        self._set_flags("0", "false")
        r, raw = self._req("GET", "/api/health")
        data = json.loads(raw)
        self.assertNotIn("simple_dock", data)
        self.assertNotIn("canvas_v1", data)

    # ---------- 2. static assets ----------
    def test_static_asset_routes(self):
        assets = [
            ("/lens_dock.js", "lens_dock.js", "javascript"),
            ("/lens_dock.css", "lens_dock.css", "text/css"),
            ("/canvas_contract.js", "canvas_contract.js", "javascript"),
            ("/canvas_runtime.js", "canvas_runtime.js", "javascript"),
            ("/canvas.css", "canvas.css", "text/css"),
        ]
        for path, filename, ctype in assets:
            r, raw = self._req("GET", path)
            self.assertEqual(r.status, 200, path)
            self.assertIn(ctype, r.getheader("Content-Type", ""), path)
            self.assertEqual(raw, (ROOT / filename).read_bytes())
        # canvas_layout.js may land independently (worker D): 200 JS or clean 404.
        r, raw = self._req("GET", "/canvas_layout.js")
        if (ROOT / "canvas_layout.js").is_file():
            self.assertEqual(r.status, 200)
            self.assertIn("javascript", r.getheader("Content-Type", ""))
        else:
            self.assertEqual(r.status, 404)
            self.assertIn("error", json.loads(raw))
        # Unknown paths 404 cleanly; host guard still applies to static routes.
        r, _ = self._req("GET", "/canvas_missing.js")
        self.assertEqual(r.status, 404)
        r, _ = self._req("GET", "/lens_dock.js", host="evil.example")
        self.assertEqual(r.status, 403)

    # ---------- 3. cache race through the real HTTP path ----------
    def test_canvas_provider_usage_for_streamed_and_plain_responses(self):
        content = json.dumps(SCENE_PLAN)
        frames = [
            {"model": "demo-model", "choices": [{"delta": {"content": content}}]},
            {"choices": [], "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}},
        ]
        stream = "".join("data: " + json.dumps(d) + "\n\n" for d in frames) + "data: [DONE]\n\n"
        plain = json.dumps({"model": "demo-model", "choices": [{"message": {"content": content}}],
                            "usage": {"prompt_tokens": 100, "completion_tokens": 20}})
        self._set_flags(canvas="1")
        for i, response in enumerate((stream, plain)):
            with self.subTest(i=i):
                class Provider:
                    def _post(provider, body):
                        self.assertTrue(json.loads(body)["stream_options"]["include_usage"])
                        return response.encode()

                server._CANVAS_CLIENT_OVERRIDE = canvas_planner.RichNexusPlanClient(Provider())
                rid = f"usage-{i}"
                _, raw = self._req("POST", "/api/swarm-region", self._region_payload(rid),
                                   headers={"Origin": self._origin()})
                _, done = self._assert_canvas_sequence(self._sse(raw), rid)
                self.assertEqual(done["model_requests"], 1)
                self.assertEqual(done["models_used"], ["demo-model"])
                self.assertEqual(done["total_prompt_tokens"], 100)
                self.assertEqual(done["total_completion_tokens"], 20)
                self.assertEqual(done["total_tokens"], 120)

    def test_canvas_region_cache_race_stream(self):
        self._set_flags(canvas="1")
        self.client = FakePlanClient(SCENE_PLAN, chunks=31)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        decoy = {
            "geometry": {
                "display_id": 1,
                "generation": 4,
                "blocks": {"o14": {"x": 0.2, "y": 0.3, "w": 0.1, "h": 0.1}, "bg_o99": {"x": 0.8, "y": 0.8, "w": 0.1, "h": 0.1}},
                "occupancy": [{"x": 0.2, "y": 0.3, "w": 0.1, "h": 0.1}],
                "free_zones": [{"x": 0.7, "y": 0.1, "w": 0.2, "h": 0.2}],
                "pointer": {"x": 0.5, "y": 0.5},
            },
            "placement": {"layout": "compact", "rect": {"x": 10, "y": 10, "w": 100, "h": 100}},
            "viewport": {"width": 1440, "height": 900},
            "obstacles": [{"x": 1, "y": 2, "w": 3, "h": 4}],
            "outside_text": "SECRET OUTSIDE OCR TEXT",
        }
        body = self._region_payload(**decoy)
        r, raw = self._req("POST", "/api/swarm-region", body, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self.assertTrue(r.getheader("Content-Type").startswith("text/event-stream"))
        events = self._sse(raw)
        updates, done = self._assert_canvas_sequence(events, "r-cache-1", final_mode="scene")
        self.assertEqual(done["model_requests"], 1)
        self.assertIsNone(done["total_tokens"])

        # First useful sentence is emitted immediately in rev 1, not at final.
        first = updates[0]
        self.assertFalse(first["final"])
        self.assertEqual(first["plan"].get("answer"), SCENE_PLAN["answer"])
        self.assertEqual(first["variants"], [])

        final = updates[-1]
        self.assertEqual(final["plan"]["mode"], "scene")
        self.assertEqual(final["plan"]["anchor"], "o15")
        self.assertEqual(len(final["plan"]["parts"]), 7)
        self.assertEqual([v["layout"] for v in final["variants"]], ["compact", "wide"])
        for variant in final["variants"]:
            self.assertIn("<svg", variant["svg"])
            self.assertEqual(svg_lint.lint_svg(variant["svg"]), [])
            self.assertGreater(variant["width"], 0)
            self.assertGreater(variant["height"], 0)
        self.assertTrue(any(u["variants"] for u in updates))

        # Model payload: bounded ids/text only, no local placement or pixels.
        self.assertEqual(self.client.calls, 1)
        messages = self.client.messages
        self.assertEqual(len(messages), 2)
        user_text = messages[1]["content"]
        payload = json.loads(user_text)
        self.assertEqual(payload["question"], QUESTION)
        self.assertEqual([b["id"] for b in payload["blocks"]], SOURCE_IDS)
        for b in payload["blocks"]:
            self.assertEqual(set(b.keys()), {"id", "text"})
        self.assertEqual([b["id"] for b in payload["selection"]["blocks"]], SOURCE_IDS)
        for forbidden in ("SECRET", "ZmFrZQ", "geometry", "placement", "free_zones", "viewport",
                          "obstacles", "crop_rect", "display_id", "generation", "pointer"):
            self.assertNotIn(forbidden, user_text)
        self.assertNotIn("0.38", user_text)  # no geometry coordinates sent

    # ---------- 4. screen snapshot store + legacy routes unchanged ----------
    def test_canvas_screen_uses_snapshot_store_and_legacy_routes_unchanged(self):
        self._set_flags(canvas="1")
        # Store a full-screen snapshot with OCR blocks via the existing route.
        r, raw = self._req("POST", "/api/screen-snapshot", {
            "image_b64": "ZmFrZQ==",
            "mime": "image/png",
            "width": 1440,
            "height": 900,
            "ocr_blocks": SOURCE_BLOCKS,
            "free_zones": [{"x": 0.7, "y": 0.1, "w": 0.2, "h": 0.2}],
        })
        self.assertEqual(r.status, 200)
        snap_id = json.loads(raw)["snapshot_id"]

        self.client = FakePlanClient(SCENE_PLAN, chunks=53)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-screen", {
            "canvas_v": 1,
            "request_id": "r-screen-1",
            "session_id": "sess-screen",
            "snapshot_id": snap_id,
            "prompt": QUESTION,
            "max_cards": 4,
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        updates, done = self._assert_canvas_sequence(events, "r-screen-1", final_mode="scene")
        self.assertEqual(updates[-1]["plan"]["mode"], "scene")
        payload = json.loads(self.client.messages[1]["content"])
        self.assertEqual([b["id"] for b in payload["blocks"]], SOURCE_IDS)
        self.assertNotIn("free_zones", self.client.messages[1]["content"])
        self.assertNotIn("ZmFrZQ", self.client.messages[1]["content"])

        # Legacy /api/swarm-screen (no canvas_v) is untouched even with the flag on.
        r, raw = self._req("POST", "/api/swarm-screen", {"ocr_blocks": [{"text": "hi"}]},
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self.assertEqual(self._sse(raw), [("card", {"index": 0, "label": "Fake"})])
        self.assertEqual(self.swarm.calls[-1][0], "screen")

        # Legacy /api/swarm-region is untouched too.
        r, raw = self._req("POST", "/api/swarm-region", {"crop_b64": "ZmFrZQ==", "prompt": "hi"},
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self.assertEqual(self._sse(raw), [("card", {"index": 0, "label": "Fake"})])
        self.assertEqual(self.swarm.calls[-1][0], "region")

    # ---------- 5. request gating ----------
    def test_canvas_request_gating_fresh_request_id_and_flag_off(self):
        # Flag off: canvas_v is ignored, legacy path runs (old clients preserved).
        self._set_flags(canvas=None)
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-off"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self.assertEqual(self._sse(raw), [("card", {"index": 0, "label": "Fake"})])
        self.assertEqual(self.swarm.calls[-1][0], "region")

        self._set_flags(canvas="1")
        self.client = FakePlanClient(SCENE_PLAN, chunks=80)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        # Missing / invalid request_id rejected.
        body = self._region_payload()
        body.pop("request_id")
        r, raw = self._req("POST", "/api/swarm-region", body, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 400)
        self.assertEqual(json.loads(raw)["code"], "INVALID_REQUEST_ID")
        body = self._region_payload("   ")
        r, raw = self._req("POST", "/api/swarm-region", body, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 400)
        self.assertEqual(json.loads(raw)["code"], "INVALID_REQUEST_ID")
        self.assertEqual(self.client.calls, 0)

        # Fresh request succeeds; reusing the same request_id is rejected.
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-dup"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self._assert_canvas_sequence(self._sse(raw), "r-dup", final_mode="scene")
        self.assertEqual(self.client.calls, 1)
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-dup"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 409)
        self.assertEqual(json.loads(raw)["code"], "DUPLICATE_REQUEST_ID")
        self.assertEqual(self.client.calls, 1)

        # canvas_v must be exactly integer 1.
        for bad in (2, True, "1", None):
            r, raw = self._req("POST", "/api/swarm-region",
                               self._region_payload("r-bad-%s" % bad, canvas_v=bad),
                               headers={"Origin": self._origin()})
            self.assertEqual(r.status, 200)
            self.assertEqual(self._sse(raw), [("card", {"index": 0, "label": "Fake"})])
        # Invalid crop rect / blocks rejected before streaming.
        r, raw = self._req("POST", "/api/swarm-region",
                           self._region_payload("r-bad-crop", crop_rect={"x": 0.9, "y": 0.9, "w": 0.5, "h": 0.5}),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 400)
        self.assertEqual(json.loads(raw)["code"], "INVALID_SELECTION")
        r, raw = self._req("POST", "/api/swarm-region",
                           self._region_payload("r-bad-blocks", ocr_blocks=[{"id": "x", "text": "t", "x": 0.1, "y": 0.1, "w": 0.0, "h": 0.1}]),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 400)
        self.assertEqual(json.loads(raw)["code"], "INVALID_CONTEXT")
        # Screen canvas request with no snapshot/blocks/image.
        r, raw = self._req("POST", "/api/swarm-screen",
                           {"canvas_v": 1, "request_id": "r-empty", "prompt": "hi"},
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 400)
        self.assertIn("missing", json.loads(raw)["error"])

    # ---------- 6. follow-ups ----------
    def test_followup_local_context_bounds_and_staleness(self):
        self._set_flags(canvas="1")
        self.client = FakePlanClient(SCENE_PLAN, chunks=60)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-f1", "sess-f"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self._assert_canvas_sequence(self._sse(raw), "r-f1", final_mode="scene")
        self.assertEqual(self.client.calls, 1)

        # Local follow-up: answered from the known source/control, no model call.
        self.client = FakePlanClient(exc=RuntimeError("model must not be called for a local follow-up"))
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-screen", {
            "canvas_v": 1,
            "request_id": "r-f2",
            "followup": True,
            "session_id": "sess-f",
            "prior_request_id": "r-f1",
            "question": "Which line puts it back?",
            "blocks": SOURCE_BLOCKS,
            "controls": {"step": 2, "order": "read,drop,write"},
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        updates, done = self._assert_canvas_sequence(events, "r-f2")
        self.assertEqual(done["model_requests"], 0)
        self.assertEqual(done["models_used"], [])
        self.assertEqual(done["total_tokens"], 0)
        final = updates[-1]["plan"]
        self.assertEqual(final["mode"], "mark")
        self.assertEqual(final["anchor"], "o15")
        self.assertIn("self._store[user_id]", final["answer"])
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(updates_layouts(updates[-1]), ["pin"])

        # Missing context variants are rejected.
        cases = [
            ({"followup": True, "request_id": "r-miss-1", "question": "Why?"}, "CONTEXT_MISSING"),
            ({"followup": True, "request_id": "r-miss-2", "session_id": "nope", "question": "Why?"}, "CONTEXT_MISSING"),
            ({"followup": True, "request_id": "r-miss-3", "session_id": "sess-f", "prior_request_id": "r-other", "question": "Why?"}, "CONTEXT_MISSING"),
            ({"followup": True, "request_id": "r-miss-4", "session_id": "sess-f", "question": "   "}, "INVALID_CONTEXT"),
        ]
        for extra, code in cases:
            body = {"canvas_v": 1}
            body.update(extra)
            r, raw = self._req("POST", "/api/swarm-screen", body, headers={"Origin": self._origin()})
            self.assertEqual(r.status, 400, extra)
            self.assertEqual(json.loads(raw)["code"], code, extra)
        # Follow-up branch is text-only: images / snapshots are rejected.
        for key, value in (("image_b64", "ZmFrZQ=="), ("crop_b64", "ZmFrZQ=="),
                           ("snapshot_id", "snap-1"), ("screenshot_b64", "ZmFrZQ==")):
            body = {
                "canvas_v": 1, "request_id": "r-img-%s" % key, "followup": True,
                "session_id": "sess-f", "question": "Why?", key: value,
            }
            r, raw = self._req("POST", "/api/swarm-screen", body, headers={"Origin": self._origin()})
            self.assertEqual(r.status, 400, key)
            self.assertEqual(json.loads(raw)["code"], "INVALID_FOLLOWUP", key)

        # Expired context is rejected.
        server._CANVAS_SESSIONS._items["sess-f"]["expires_at"] = time.time() - 1
        r, raw = self._req("POST", "/api/swarm-screen", {
            "canvas_v": 1, "request_id": "r-exp", "followup": True,
            "session_id": "sess-f", "question": "Why?", "blocks": SOURCE_BLOCKS,
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 400)
        self.assertEqual(json.loads(raw)["code"], "CONTEXT_EXPIRED")

        # Source moved to a new id with the same text: point at the new id, never the old.
        self.client = FakePlanClient(SCENE_PLAN, chunks=60)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-m1", "sess-m"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self._assert_canvas_sequence(self._sse(raw), "r-m1", final_mode="scene")
        moved = [
            dict(SOURCE_BLOCKS[0]),
            {"id": "o99", "text": SOURCE_BLOCKS[1]["text"], "x": 0.22, "y": 0.62, "w": 0.44, "h": 0.025},
            dict(SOURCE_BLOCKS[2]),
        ]
        self.client = FakePlanClient(exc=RuntimeError("no model call expected"))
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-screen", {
            "canvas_v": 1, "request_id": "r-m2", "followup": True,
            "session_id": "sess-m", "question": "Which line puts it back?",
            "blocks": moved, "controls": {"step": 1},
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        updates, _ = self._assert_canvas_sequence(self._sse(raw), "r-m2", source_ids=["o14", "o99", "o20"])
        final = updates[-1]["plan"]
        self.assertNotEqual(final["anchor"], "o15")
        self.assertEqual(final["anchor"], "o99")
        self.assertIn("moved", final["answer"].lower())
        self.assertEqual(self.client.calls, 0)

        # Source text changed so the old anchor no longer resolves: no old-location claim.
        self.client = FakePlanClient(SCENE_PLAN, chunks=60)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-c1", "sess-c"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self._assert_canvas_sequence(self._sse(raw), "r-c1", final_mode="scene")
        changed = [
            dict(SOURCE_BLOCKS[0]),
            {"id": "o15", "text": "self._store[user_id] = something_else()", "x": 0.22, "y": 0.41, "w": 0.44, "h": 0.025},
            dict(SOURCE_BLOCKS[2]),
        ]
        self.client = FakePlanClient(exc=RuntimeError("no model call expected"))
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-screen", {
            "canvas_v": 1, "request_id": "r-c2", "followup": True,
            "session_id": "sess-c", "question": "Which line puts it back?",
            "blocks": changed,
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        updates, _ = self._assert_canvas_sequence(self._sse(raw), "r-c2", source_ids=["o14", "o15", "o20"])
        final = updates[-1]["plan"]
        self.assertEqual(final["anchor"], "")
        self.assertNotEqual(final["mode"], "mark")
        self.assertIn("source changed", final["answer"].lower())

        # Follow-up without current blocks must never claim the old location either.
        self.client = FakePlanClient(SCENE_PLAN, chunks=80)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-n1", "sess-n"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self._assert_canvas_sequence(self._sse(raw), "r-n1", final_mode="scene")
        self.client = FakePlanClient(SCENE_PLAN, chunks=80)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-screen", {
            "canvas_v": 1, "request_id": "r-n2", "followup": True,
            "session_id": "sess-n", "question": "Why does that happen?",
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        self.assertEqual(self.client.calls, 1)
        updates, _ = self._assert_canvas_sequence(self._sse(raw), "r-n2")
        self.assertEqual(updates[-1]["plan"]["anchor"], "")
        # Model context had no old anchor/source snapshot to claim.
        prior_payload = json.loads(self.client.messages[1]["content"])["prior"]
        self.assertEqual(prior_payload["anchor"], "")
        self.assertEqual(prior_payload["source_blocks"], [])

    # ---------- 7. deepen privacy ----------
    def test_deepen_rejects_images_and_raw_ocr_and_bounds_text(self):
        self._set_flags(canvas="1")
        for key, value in (("image_b64", "ZmFrZQ=="), ("crop_b64", "ZmFrZQ=="),
                           ("screenshot_b64", "ZmFrZQ=="), ("ocr_blocks", SOURCE_BLOCKS),
                           ("ocr_text", "secret screen text"), ("crop", CROP_RECT)):
            r, raw = self._req("POST", "/api/swarm-deepen", {
                "term": "Cache", "context": "bounded", "prompt": "Why?", key: value,
            }, headers={"Origin": self._origin()})
            self.assertEqual(r.status, 400, key)
            self.assertEqual(json.loads(raw)["code"], "TEXT_ONLY", key)
        self.assertEqual(self.swarm.calls, [])

        r, raw = self._req("POST", "/api/swarm-deepen", {
            "term": "Cache",
            "context": "x" * 5000,
            "prompt": "y" * 5000,
        }, headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        self.assertEqual(events[-1][0], "swarm_done")
        self.assertEqual(self.swarm.calls[-1][0], "deepen")
        kw = self.swarm.calls[-1][1]
        self.assertLessEqual(len(kw["context"]), 2000)
        self.assertLessEqual(len(kw["prompt"]), 2000)
        for forbidden in ("image_b64", "crop_b64", "ocr_blocks", "ocr_text", "screenshot_b64"):
            self.assertNotIn(forbidden, kw)
        # Untrusted origins remain blocked on the guarded screen route.
        r, _ = self._req("POST", "/api/swarm-screen",
                         {"canvas_v": 1, "request_id": "r-evil", "ocr_blocks": SOURCE_BLOCKS},
                         headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status, 403)

    # ---------- 8. fallback, errors, offline local planning ----------
    def test_canvas_stream_fallback_on_invalid_final_drawing(self):
        self._set_flags(canvas="1")
        planner = server._get_canvas_modules()["planner"]
        ctx = planner.build_context(
            question=QUESTION,
            blocks=None,
            selection={"crop": CROP_RECT, "ocr_blocks": SOURCE_BLOCKS, "verified": True, "prompt": ""},
            now=100.0,
        )
        orig = canvas_render.compile_variants

        def boom(plan, scene_id, *, source_ids=None):
            if plan.get("mode") in ("scene", "mark"):
                raise canvas_render.CanvasRenderError("simulated lint failure")
            return orig(plan, scene_id, source_ids=source_ids)

        canvas_render.compile_variants = boom
        try:
            events = []
            res = swarm_engine.stream_canvas(
                ctx, lambda ev, d: events.append((ev, d)),
                client=FakePlanClient(SCENE_PLAN, chunks=40),
                request_id="r-render-fail", scene_id="s-render-fail",
            )
        finally:
            canvas_render.compile_variants = orig
        self.assertTrue(res["ok"])
        updates, done = self._assert_canvas_sequence(events, "r-render-fail")
        final = updates[-1]["plan"]
        self.assertEqual(final["mode"], "answer")
        self.assertEqual(final["answer"], SCENE_PLAN["answer"])
        self.assertEqual(final["parts"], [])
        self.assertEqual([v["layout"] for v in updates[-1]["variants"]], ["answer"])

    def test_canvas_invalid_model_output_salvages_sentence(self):
        self._set_flags(canvas="1")
        bad = {
            "v": 1, "mode": "scene",
            "answer": "A pending fetch can put the old value back after invalidation.",
            "anchor": "o15", "basis": "illustration",
            "parts": [{"id": "x", "op": "bogus", "effect": "none", "label": "Bad", "refs": [], "sources": ["o14"]}],
        }
        self.client = FakePlanClient(bad, chunks=25)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-salvage"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        updates, _ = self._assert_canvas_sequence(events, "r-salvage")
        final = updates[-1]["plan"]
        self.assertEqual(final["mode"], "answer")
        self.assertEqual(final["answer"], SCENE_PLAN["answer"])
        self.assertNotIn("bogus", json.dumps(final))

    def test_canvas_model_error_emits_single_error_and_closes(self):
        self._set_flags(canvas="1")
        self.client = FakePlanClient(exc=RuntimeError("offline model failure"))
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-err"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        self.assertEqual([e[0] for e in events], ["error"])
        self.assertEqual(events[0][1]["request_id"], "r-err")
        self.assertIn("offline model failure", events[0][1]["error"])
        self.assertEqual(self.client.calls, 1)

    def test_canvas_offline_local_planning_without_model(self):
        self._set_flags(canvas="1")
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = None
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload(
            "r-local", prompt="Where is the deletion?"),
            headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        updates, _ = self._assert_canvas_sequence(events, "r-local")
        final = updates[-1]["plan"]
        self.assertEqual(final["mode"], "mark")
        self.assertEqual(final["anchor"], "o20")
        self.assertEqual([v["layout"] for v in updates[-1]["variants"]], ["pin"])

    def test_canvas_nonstreaming_dict_response(self):
        self._set_flags(canvas="1")
        self.client = FakePlanClient(SCENE_PLAN, return_dict=True)
        server._CANVAS_CLIENT_OVERRIDE = self.client
        r, raw = self._req("POST", "/api/swarm-region", self._region_payload("r-dict"),
                           headers={"Origin": self._origin()})
        self.assertEqual(r.status, 200)
        events = self._sse(raw)
        updates, _ = self._assert_canvas_sequence(events, "r-dict", final_mode="scene")
        self.assertEqual(updates[-1]["plan"]["mode"], "scene")
        self.assertEqual(self.client.calls, 1)

    # ---------- 9. overlay wiring markers ----------
    def test_overlay_loads_modules_and_uses_shared_dispatcher(self):
        html = (ROOT / "overlay.html").read_text()
        for needle in (
            'src="/canvas_contract.js"',
            'src="/canvas_layout.js"',
            'src="/canvas_runtime.js"',
            'src="/lesson_contract.js"',
            'src="/lesson_runtime.js"',
            'src="/lens_dock.js"',
            'href="/lens_dock.css"',
            'href="/canvas.css"',
            'href="/lesson.css"',
            "/api/health",
            "simple_dock",
            "canvas_v1",
            "canvas_v2",
            "dispatchAction",
            "createDock",
            "createCanvas",
            "createLessonCanvas",
            "handleSceneUpdate",
            "handleLessonUpdate",
            "case 'scene_update'",
            "case 'lesson_update'",
            "canvas_v: canvasState.canvasV",
            "followup: true",
            "onSourceHighlight",
            "reportHitRegions",
            "hc-simple-dock-on",
            "prefersReducedMotion",
            "getAnchorRect",
            "getObstacles",
            "solveLayout",
            "HoneycombCanvasLayout",
            "setWatch",
            "hc-canvas-card",
        ):
            self.assertIn(needle, html, needle)
        # All ten dock actions are handled by the single dispatcher.
        for action in ("select", "submit", "explain_screen", "draw", "explain_drawing",
                       "tour", "watch", "stop", "dismiss", "clear"):
            self.assertIn("case '%s':" % action, html, action)
        # Simple dock hides the legacy chrome without removing its handlers.
        self.assertIn("body.hc-simple-dock-on #mainDock", html)


def updates_layouts(update):
    return [v["layout"] for v in update.get("variants", [])]


if __name__ == "__main__":
    unittest.main()
