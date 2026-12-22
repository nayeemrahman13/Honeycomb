"""Offline integration tests for the Canvas v2 generative-diagrams rollout.

Drives the negotiated lesson path through the real HTTP/SSE routes with an
injected fake model client (and the offline local planner). No live model,
network, capture, or API key is used.

Run: python3 -m unittest -q test_lesson_integration
"""
import http.client
import json
import os
import threading
import unittest

import lesson_contract
import lesson_planner
import server
import swarm_engine

SOURCE_BLOCKS = [
    {"id": "o1", "text": "2x + 3 = 11", "x": 0.22, "y": 0.38, "w": 0.12, "h": 0.025},
    {"id": "o2", "text": "Whatever you do to one side, do to the other.", "x": 0.22, "y": 0.44, "w": 0.42, "h": 0.025},
]
SOURCE_IDS = [b["id"] for b in SOURCE_BLOCKS]
CROP_RECT = {"x": 0.2, "y": 0.35, "w": 0.5, "h": 0.15}

# Flagship-style NDJSON a model would stream for the algebra circle.
MODEL_RECORDS = "\n".join([
    json.dumps({"subject": "Solving 2x + 3 = 11", "depth": "simulation",
                "anchor": "o1", "expandable": ["check by substitution"]}),
    json.dumps({"id": "b1", "caption": "Both sides weigh the same.",
                "basis": "source", "sources": ["o1"],
                "elements": [{"t": "equation", "id": "e1", "expression": "2x + 3 = 11",
                              "highlight": ["+ 3"]}]}),
    json.dumps({"id": "b2", "caption": "Remove 3 from both sides, then split.",
                "basis": "illustration",
                "elements": [{"t": "equation", "id": "e2", "expression": "2x = 8"},
                             {"t": "equation", "id": "e3", "expression": "x = 4"}],
                "interaction": {"kind": "step", "id": "x1", "prompt": "Step through.",
                                "steps": [{"label": "remove 3", "reveal": ["e2"], "highlight": ["e1"]},
                                          {"label": "split into 2", "reveal": ["e3"], "highlight": ["e2"]}]}}),
    json.dumps({"beat": "b1", "text": "The equation appears verbatim in the selection.",
                "basis": "source", "sources": ["o1"]}),
])


class FakeLessonClient:
    def __init__(self, text=MODEL_RECORDS, exc=None):
        self.text = text
        self.exc = exc
        self.calls = 0
        self.messages = None
        self.last_usage = {"prompt_tokens": 25, "completion_tokens": 120,
                           "total_tokens": 145, "model": "fake-model"}

    def stream_json(self, messages, on_delta):
        self.calls += 1
        self.messages = messages
        if self.exc is not None:
            raise self.exc
        for i in range(0, len(self.text), 11):
            on_delta(self.text[i:i + 11])
        return self.text


class FakeSwarm:
    """Snapshot store + legacy emitters + real swarm_engine lesson streaming."""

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

    def stream_canvas(self, context, emit, **kw):
        self.calls.append(("canvas", kw.get("request_id")))
        return swarm_engine.stream_canvas(context, emit, **kw)

    def stream_lesson_canvas(self, context, emit, **kw):
        self.calls.append(("lesson", kw.get("request_id")))
        return swarm_engine.stream_lesson_canvas(
            context, emit,
            client=kw.get("client"),
            request_id=kw.get("request_id"),
            lesson_id=kw.get("lesson_id"),
            on_final=kw.get("on_final"),
        )


class LessonHTTPTestBase(unittest.TestCase):
    """Shared loopback HTTP/SSE harness with an injected fake model client."""

    source_blocks = SOURCE_BLOCKS
    crop_rect = CROP_RECT
    env_names = (
        "HONEYCOMB_SIMPLE_DOCK", "HONEYCOMB_CANVAS", "HONEYCOMB_CANVAS_V2",
        "HONEYCOMB_CANVAS_OFFLINE", "HONEYCOMB_EXTENSION_IDS",
        "HONEYCOMB_QUICK_EXPLAIN",
    )

    def setUp(self):
        self._env = {k: os.environ.get(k) for k in self.env_names}
        for k in self.env_names:
            os.environ.pop(k, None)

        self.swarm = FakeSwarm()
        self.client = FakeLessonClient()
        self._orig = {
            "swarm": server._SWARM_MOD,
            "fn_swarm": server._get_swarm,
            "fn_key": server._load_key,
            "fn_nexus": server._get_nexus,
            "fn_lesson_stream": server._get_lesson_stream,
            "client_override": server._CANVAS_CLIENT_OVERRIDE,
            "lesson_mods": server.LESSON_MODS,
        }
        server._get_swarm = lambda: self.swarm
        server._load_key = lambda: "fake-key"

        def _no_nexus():
            raise AssertionError("live model/network call attempted in an offline test")

        server._get_nexus = _no_nexus
        server._CANVAS_CLIENT_OVERRIDE = None
        server._CANVAS_SESSIONS.clear()
        server._CANVAS_REQUESTS.clear()
        server.LESSON_MODS = None

        self.httpd = server.HoneycombServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.httpd.allowed_port = self.port
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server._SWARM_MOD = self._orig["swarm"]
        server._get_swarm = self._orig["fn_swarm"]
        server._load_key = self._orig["fn_key"]
        server._get_nexus = self._orig["fn_nexus"]
        server._get_lesson_stream = self._orig["fn_lesson_stream"]
        server._CANVAS_CLIENT_OVERRIDE = self._orig["client_override"]
        server._CANVAS_SESSIONS.clear()
        server._CANVAS_REQUESTS.clear()
        server.LESSON_MODS = self._orig["lesson_mods"]
        for k, v in self._env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    # ---------- helpers ----------
    def _req(self, method, path, body=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        h = {"Host": "127.0.0.1:%d" % self.port}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
            h["Content-Length"] = str(len(data))
        conn.request(method, path, body=data, headers=h)
        resp = conn.getresponse()
        raw = resp.read()
        conn.close()
        return resp, raw

    def _sse(self, raw):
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

    def _region_payload(self, request_id="r-lesson-1", session_id="sess-lesson", **extra):
        body = {
            "canvas_v": 2,
            "request_id": request_id,
            "session_id": session_id,
            "crop_b64": "ZmFrZQ==",
            "mime": "image/jpeg",
            "crop_rect": self.crop_rect,
            "ocr_text": " ".join(b["text"] for b in self.source_blocks),
            "ocr_blocks": self.source_blocks,
            "prompt": "",
            "has_user_ink": False,
        }
        body.update(extra)
        return body


class LessonIntegrationTest(LessonHTTPTestBase):
    def _assert_lesson_sequence(self, events, request_id, expect_final_phase="complete"):
        self.assertTrue(events, "no SSE events")
        names = [e[0] for e in events]
        self.assertEqual(names[-1], "swarm_done")
        self.assertEqual(names.count("swarm_done"), 1)
        self.assertNotIn("quick_object", names)
        self.assertNotIn("diagram_card", names)
        self.assertNotIn("card", names)
        updates = [d for ev, d in events if ev == "lesson_update"]
        self.assertGreaterEqual(len(updates), 2)
        self.assertEqual([u["rev"] for u in updates], list(range(1, len(updates) + 1)))
        self.assertEqual([u["final"] for u in updates].count(True), 1)
        self.assertTrue(updates[-1]["final"])
        self.assertFalse(any(u["final"] for u in updates[:-1]))
        self.assertEqual(events[-2][0], "lesson_update")
        self.assertTrue(events[-2][1]["final"])
        lesson_ids = {u["lesson_id"] for u in updates}
        self.assertEqual(len(lesson_ids), 1)
        for u in updates:
            self.assertEqual(u["v"], 2)
            self.assertEqual(u["request_id"], request_id)
            chk = lesson_contract.validate_lesson_update(
                u, source_ids=SOURCE_IDS, verified_crop=True
            )
            self.assertTrue(chk["ok"], chk["errors"])
        self.assertEqual(updates[-1]["phase"], expect_final_phase)
        # Progressive: the first snapshot is a useful preview on its own.
        first = updates[0]["lesson"]["beats"][0]
        self.assertTrue(first["elements"])
        # Coalescing: no repeated non-final snapshots.
        sigs = [json.dumps(u["lesson"], sort_keys=True) for u in updates if not u["final"]]
        for a, b in zip(sigs, sigs[1:]):
            self.assertNotEqual(a, b)
        done = events[-1][1]
        self.assertTrue(done.get("ok"))
        self.assertEqual(done.get("mode"), "lesson")
        self.assertEqual(done.get("request_id"), request_id)
        self.assertEqual(done.get("rev"), updates[-1]["rev"])
        self.assertEqual(done.get("lesson_id"), updates[-1]["lesson_id"])
        return updates, done

    # ---------- tests ----------
    def test_health_advertises_v2_only_when_enabled(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        resp, raw = self._req("GET", "/api/health")
        health = json.loads(raw)
        self.assertTrue(health["canvas_v2"])
        self.assertNotIn("canvas_v1", health)
        os.environ.pop("HONEYCOMB_CANVAS_V2", None)
        resp, raw = self._req("GET", "/api/health")
        health = json.loads(raw)
        self.assertNotIn("canvas_v2", health)

    def test_static_asset_routes(self):
        for path, ctype in (
            ("/lesson_contract.js", "application/javascript"),
            ("/lesson_runtime.js", "application/javascript"),
            ("/lesson.css", "text/css"),
        ):
            resp, raw = self._req("GET", path)
            self.assertEqual(resp.status, 200, path)
            self.assertIn(ctype, resp.headers.get("Content-Type", ""))
            self.assertGreater(len(raw), 1000, path)

    def test_blank_circle_gets_full_lesson_stream(self):
        """Product bar #1: circle with an EMPTY question teaches a full lesson."""
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = self.client
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(prompt=""))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        updates, done = self._assert_lesson_sequence(events, "r-lesson-1")
        lesson = updates[-1]["lesson"]
        self.assertEqual(len(lesson["beats"]), 2)
        self.assertTrue(lesson.get("claims"))
        self.assertEqual(self.client.calls, 1)
        # The model saw a teach request, never an automatic scan.
        payload = json.loads(self.client.messages[1]["content"])
        self.assertTrue(payload["flags"]["blank_circle"])
        self.assertFalse(payload["flags"]["automatic"])

    def test_circle_with_question_and_ocr_outside_crop(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = self.client
        outside = [{"id": "o9", "text": "unrelated paragraph", "x": 0.9, "y": 0.9, "w": 0.05, "h": 0.02}]
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-lesson-2",
                                                    prompt="how do I isolate x?",
                                                    ocr_blocks=SOURCE_BLOCKS + outside))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        updates, _ = self._assert_lesson_sequence(events, "r-lesson-2")
        # The model payload only carries blocks inside the authorized crop.
        payload = json.loads(self.client.messages[1]["content"])
        ids = [b["id"] for b in payload["blocks"]]
        self.assertEqual(ids, SOURCE_IDS)
        self.assertEqual(payload["question"], "how do I isolate x?")

    def test_wordless_circle_sends_only_the_authorized_crop(self):
        """A circled figure (no OCR text) is taught from the crop image itself."""
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        figure_records = "\n".join([
            json.dumps({"subject": "The circled figure", "depth": "relationship", "anchor": "selection"}),
            json.dumps({"id": "b1", "caption": "Two boxes feed one arrow.", "basis": "illustration",
                        "elements": [{"t": "node", "id": "n1", "label": "encoder", "shape": "box"}]}),
            json.dumps({"id": "b2", "caption": "The arrow carries context.", "basis": "illustration",
                        "elements": [{"t": "node", "id": "n2", "label": "decoder", "shape": "box"},
                                     {"t": "link", "from": "n1", "to": "n2", "style": "arrow"}]}),
        ])
        client = FakeLessonClient(text=figure_records)
        server._CANVAS_CLIENT_OVERRIDE = client
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-lesson-fig", ocr_blocks=[], ocr_text=""))
        self.assertEqual(resp.status, 200)
        names = [ev for ev, _ in self._sse(raw)]
        self.assertIn("lesson_update", names)
        self.assertEqual(names[-1], "swarm_done")
        parts = client.messages[1]["content"]
        self.assertIsInstance(parts, list)
        images = [p for p in parts if p.get("type") == "image_url"]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["image_url"]["url"], "data:image/jpeg;base64,ZmFrZQ==")
        payload = json.loads(parts[0]["text"])
        self.assertTrue(payload["flags"]["blank_circle"])
        self.assertTrue(payload["flags"]["has_crop_image"])

    def test_client_disconnect_stops_the_model_stream(self):
        """Clear / Space switch drop the SSE connection; generation must stop."""
        import socket
        import time

        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        lines = [json.dumps({"subject": "Long lesson", "depth": "architecture", "anchor": "o1"})]
        for i in range(1, 7):
            lines.append(json.dumps({
                "id": "b%d" % i, "caption": "Beat %d." % i, "basis": "source", "sources": ["o1"],
                "elements": [{"t": "node", "id": "n%d" % i, "label": "step %d" % i, "shape": "box"}]}))

        class SlowClient:
            def __init__(self):
                self.sent = 0
                self.aborted = threading.Event()

            def stream_json(self, messages, on_delta):
                try:
                    for line in lines:
                        on_delta(line + "\n")
                        self.sent += 1
                        time.sleep(0.15)
                except BaseException:
                    self.aborted.set()
                    raise
                return "\n".join(lines)

        client = SlowClient()
        server._CANVAS_CLIENT_OVERRIDE = client
        body = json.dumps(self._region_payload(request_id="r-gone")).encode()
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        sock.sendall((
            "POST /api/explain-region HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n"
            "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % (self.port, len(body))
        ).encode() + body)
        buf = b""
        while b"lesson_update" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                break
            buf += chunk
        self.assertIn(b"lesson_update", buf)
        sock.close()
        self.assertTrue(client.aborted.wait(3), "model stream kept running after disconnect")
        self.assertLess(client.sent, len(lines))

    def test_nexus_model_pin_is_server_owned(self):
        from unittest.mock import patch
        model = "accounts/fireworks/models/glm-5p3-flash"
        with patch.dict(os.environ, HONEYCOMB_NEXUS_MODEL=model), \
                patch.object(server.inference, "PROVIDER", "nexus"), \
                patch.object(server, "_get_nexus", return_value=object()):
            client = server._get_lesson_client(
                {"kind": "circle", "question": "", "model": "ignored"})
            self.assertEqual(client.build_request([])["model"], model)
            self.assertEqual(json.loads(self._req("GET", "/api/health")[1])["lesson_model"], model)

    def test_live_lesson_client_cap_fits_a_full_lesson(self):
        sentinel = object()
        server._get_nexus = lambda: sentinel
        client = server._get_lesson_client({})
        self.assertIs(client.nexus, sentinel)
        self.assertEqual(client.max_tokens, lesson_planner.MAX_OUTPUT_TOKENS)
        self.assertGreaterEqual(client.max_tokens, 1600)

    def test_request_gating(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = self.client
        # Missing request_id
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id=""))
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(raw)["code"], "INVALID_REQUEST_ID")
        # Duplicate request_id
        resp, _ = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-dup"))
        self.assertEqual(resp.status, 200)
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-dup"))
        self.assertEqual(resp.status, 409)
        self.assertEqual(json.loads(raw)["code"], "DUPLICATE_REQUEST_ID")
        # Invalid crop
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-bad", crop_rect={"x": 2, "y": 0, "w": 0, "h": 0}))
        self.assertEqual(resp.status, 400)
        # Flag off: legacy region path, no lesson events
        os.environ.pop("HONEYCOMB_CANVAS_V2", None)
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-off"))
        self.assertEqual(resp.status, 200)
        names = [e[0] for e in self._sse(raw)]
        self.assertIn("card", names)  # legacy FakeSwarm path
        self.assertNotIn("lesson_update", names)

    def test_followup_text_only_and_params(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = self.client
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-f1"))
        self.assertEqual(resp.status, 200)
        # Follow-up without prior context for a fresh session: rejected.
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-f2", "session_id": "sess-other",
            "followup": True, "question": "why?",
        })
        self.assertEqual(resp.status, 400)
        # Images are rejected on the follow-up branch.
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-f3", "session_id": "sess-lesson",
            "followup": True, "question": "why?", "crop_b64": "ZmFrZQ==",
        })
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(raw)["code"], "INVALID_FOLLOWUP")
        # Valid text-only follow-up after the finalized lesson.
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-f4", "session_id": "sess-lesson",
            "followup": True, "question": "Which step puts it back?",
            "blocks": SOURCE_BLOCKS, "params": {"angle": 25},
            "prior_request_id": "r-f1",
        })
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        self._assert_lesson_sequence(events, "r-f4")
        # The prior carried the lesson forward.
        payload = json.loads(self.client.messages[1]["content"])
        self.assertTrue(payload.get("prior"))
        self.assertTrue(payload["prior"]["beats"])
        self.assertEqual(payload["prior"]["params"].get("angle"), 25)

    def test_offline_local_lesson_no_model(self):
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        resp, raw = self._req("GET", "/api/health")
        self.assertTrue(json.loads(raw)["canvas_v2"])
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-off2"))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        updates, done = self._assert_lesson_sequence(events, "r-off2")
        self.assertEqual(done.get("model_requests"), 0)
        lesson = updates[-1]["lesson"]
        # The offline lesson quotes the source and teaches the equation.
        self.assertGreaterEqual(len(lesson["beats"]), 3)
        self.assertEqual(lesson["anchor"], "selection")

    def test_model_error_midstream_yields_partial_final(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        partial_text = "\n".join(MODEL_RECORDS.splitlines()[:2]) + "\n"
        client = FakeLessonClient(partial_text)

        def cut(messages, on_delta):
            for i in range(0, len(client.text), 11):
                on_delta(client.text[i:i + 11])
            raise RuntimeError("connection reset")

        client.stream_json = cut
        server._CANVAS_CLIENT_OVERRIDE = client
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-cut"))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        updates, done = self._assert_lesson_sequence(events, "r-cut", expect_final_phase="partial")
        self.assertEqual(len(updates[-1]["lesson"]["beats"]), 1)
        self.assertTrue(done.get("ok"))

    def test_model_error_before_first_beat_emits_single_error(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = FakeLessonClient("", exc=RuntimeError("boom"))
        resp, raw = self._req("POST", "/api/explain-region", self._region_payload(request_id="r-boom"))
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        names = [e[0] for e in events]
        self.assertEqual(names, ["error"])
        self.assertEqual(events[0][1]["code"], "MODEL_ERROR")

    def test_automatic_empty_screen_is_quiet(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        # The quiet path returns before any model call; the override client
        # below must never be invoked (calls stays 0).
        server._CANVAS_CLIENT_OVERRIDE = self.client
        snap_id = self.swarm.get_snapshot_store().put(
            image_b64="Zg==", mime="image/jpeg", ocr_blocks=[])
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-quiet", "session_id": "sess-lesson",
            "snapshot_id": snap_id, "prompt": "",
        })
        self.assertEqual(self.client.calls, 0)
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        done = [d for ev, d in events if ev == "swarm_done"]
        self.assertEqual(len(done), 1)
        self.assertTrue(done[0].get("quiet"))
        self.assertNotIn("lesson_update", [e[0] for e in events])

    def test_manual_explain_screen_without_question_teaches(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = self.client
        snap_id = self.swarm.get_snapshot_store().put(
            image_b64="Zg==", mime="image/jpeg", ocr_blocks=SOURCE_BLOCKS)
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-manual-screen", "session_id": "sess-lesson",
            "snapshot_id": snap_id, "prompt": "", "automatic": False,
        })
        self.assertEqual(resp.status, 200)
        self.assertIn("lesson_update", [e[0] for e in self._sse(raw)])
        payload = json.loads(self.client.messages[1]["content"])
        self.assertEqual(payload["request_kind"], "ask")
        self.assertFalse(payload["flags"]["automatic"])

    def test_v1_negotiation_still_routes_to_canvas_v1(self):
        """Both flags on: canvas_v 1 → v1 path, canvas_v 2 → lesson path."""
        os.environ["HONEYCOMB_CANVAS"] = "1"
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"

        class V1Client:
            def __init__(self):
                self.calls = 0

            def stream_json(self, messages, on_delta):
                self.calls += 1
                return {"v": 1, "mode": "answer",
                        "answer": "A short grounded answer.",
                        "anchor": "o1", "basis": "source", "parts": []}

        server._CANVAS_CLIENT_OVERRIDE = V1Client()
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-v1", canvas_v=1))
        self.assertEqual(resp.status, 200)
        names = [e[0] for e in self._sse(raw)]
        self.assertIn("scene_update", names)
        self.assertNotIn("lesson_update", names)
        # And v2 still routes to the lesson path with the same flags on.
        server._CANVAS_CLIENT_OVERRIDE = self.client
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-v2b", canvas_v=2))
        self.assertEqual(resp.status, 200)
        names = [e[0] for e in self._sse(raw)]
        self.assertIn("lesson_update", names)
        self.assertNotIn("scene_update", names)

    def test_http_region_streams_mocked_image_gen_asset_and_tone(self):
        from unittest import mock

        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        ill_records = "\n".join([
            json.dumps({"subject": "Volcano cutaway", "depth": "relationship", "anchor": "o1"}),
            json.dumps({
                "id": "b1",
                "caption": "Magma rises through the central vent.",
                "basis": "illustration",
                "sources": ["o1"],
                "elements": [{
                    "t": "illustration",
                    "id": "il1",
                    "prompt": "Cross-section cutaway of a composite volcano with glowing magma chamber",
                    "style": "cutaway",
                    "aspect": "4:3",
                    "alt": "Volcano diagram",
                }],
            }),
        ])
        server._CANVAS_CLIENT_OVERRIDE = FakeLessonClient(text=ill_records)
        calls = []

        def fake_gen(prompt, *, style="editorial_ink", tone="light", aspect="4:3"):
            calls.append({"prompt": prompt, "style": style, "tone": tone, "aspect": aspect})
            return {
                "ok": True,
                "data_url": "data:image/webp;base64,UklGRg==",
                "mime": "image/webp",
                "width": 640,
                "height": 480,
                "elapsed_ms": 123.4,
                "cached": False,
                "model": "FLUX.1-schnell",
            }

        import image_gen

        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration", side_effect=fake_gen):
            resp, raw = self._req(
                "POST", "/api/explain-region",
                self._region_payload(request_id="r-ill-http", tone="dark"),
            )
        self.assertEqual(resp.status, 200)
        events = self._sse(raw)
        names = [e[0] for e in events]
        self.assertIn("lesson_asset", names)
        self.assertEqual(names[-1], "swarm_done")
        first_update_idx = names.index("lesson_update")
        asset_idx = names.index("lesson_asset")
        self.assertLess(first_update_idx, asset_idx)
        asset = events[asset_idx][1]
        chk = lesson_contract.validate_lesson_asset(asset)
        self.assertTrue(chk["ok"], chk["errors"])
        self.assertEqual(asset["element_id"], "il1")
        self.assertEqual(asset["style"], "cutaway")
        self.assertEqual(asset["alt"], "Volcano diagram")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["tone"], "dark")
        self.assertEqual(events[-1][1]["assets_emitted"], 1)
        self.assertEqual(events[-1][1]["asset_ms"], [123.4])


class LessonAssetStreamingTest(unittest.TestCase):
    """Parallel illustration asset streaming tests for lesson_stream.py."""

    def _context(self, tone="light"):
        flags = {"tone": tone} if tone is not None else {}
        return lesson_planner.build_lesson_context(
            kind="circle",
            question="",
            blocks=SOURCE_BLOCKS,
            selection={"crop": CROP_RECT, "ocr_blocks": SOURCE_BLOCKS, "verified": True, "prompt": ""},
            flags=flags,
        )

    def _two_illustration_ndjson(self, include_src_on_first=False):
        first_elem = {
            "t": "illustration",
            "id": "il1",
            "prompt": "Cutaway view of a composite volcano magma chamber",
            "style": "cutaway",
            "aspect": "4:3",
            "alt": "Volcano",
        }
        if include_src_on_first:
            first_elem["src"] = "data:image/webp;base64,QUJD"
        return "\n".join([
            json.dumps({"subject": "Volcano and leaf", "depth": "relationship", "anchor": "o1"}),
            json.dumps({
                "id": "b1",
                "caption": "Example: magma rises from deep underground.",
                "basis": "illustration",
                "sources": ["o1"],
                "elements": [first_elem],
            }),
            json.dumps({
                "id": "b2",
                "caption": "Example: a leaf cutaway shows layered tissue.",
                "basis": "illustration",
                "sources": ["o1"],
                "elements": [{
                    "t": "illustration",
                    "id": "il2",
                    "prompt": "Botanical cross-section of a green leaf cell layer",
                    "style": "watercolor",
                    "aspect": "16:9",
                }],
            }),
        ])

    def _ok_result(self, tag="AA==", ms=42.5, cached=False):
        return {
            "ok": True,
            "data_url": f"data:image/webp;base64,{tag}",
            "mime": "image/webp",
            "width": 640,
            "height": 480,
            "elapsed_ms": ms,
            "cached": cached,
            "model": "FLUX.1-schnell",
        }

    def test_parallel_prefix_and_final_dispatch_and_ordering(self):
        import time
        import lesson_stream

        first_started = threading.Event()
        events = []
        emit_active = {"count": 0, "max_concurrent": 0}
        emit_probe_lock = threading.Lock()
        gen_calls = []
        gen_lock = threading.Lock()

        def emit(ev, data):
            with emit_probe_lock:
                emit_active["count"] += 1
                emit_active["max_concurrent"] = max(emit_active["max_concurrent"], emit_active["count"])
            try:
                time.sleep(0.01)
                events.append((ev, data))
            finally:
                with emit_probe_lock:
                    emit_active["count"] -= 1

        def gen(prompt, *, style="editorial_ink", tone="light", aspect="4:3"):
            with gen_lock:
                gen_calls.append((prompt, style, tone, aspect))
            if "volcano" in prompt.lower():
                first_started.set()
                time.sleep(0.08)
                return self._ok_result("QUFB", ms=80.0, cached=False)
            time.sleep(0.02)
            return self._ok_result("QkJC", ms=20.0, cached=True)

        text = self._two_illustration_ndjson()
        lines = text.splitlines()

        class StagedClient:
            def stream_json(self, messages, on_delta):
                on_delta(lines[0] + "\n" + lines[1] + "\n")
                # Confirm prefix dispatched il1 while stream is still open.
                assert first_started.wait(1.0), "prefix illustration did not start in parallel"
                on_delta(lines[2] + "\n")
                return text

        res = lesson_stream.stream_lesson_canvas(
            self._context(tone="dark"),
            emit,
            client=StagedClient(),
            request_id="r-par-1",
            lesson_id="l-par-1",
            image_generator=gen,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(emit_active["max_concurrent"], 1, "emit calls must be strictly serialized")
        self.assertEqual(len(gen_calls), 2, "each illustration id must be dispatched once")
        self.assertTrue(all(tone == "dark" for _, _, tone, _ in gen_calls))

        assets = [d for ev, d in events if ev == "lesson_asset"]
        self.assertEqual(len(assets), 2)
        self.assertEqual({a["element_id"] for a in assets}, {"il1", "il2"})
        for asset in assets:
            chk = lesson_contract.validate_lesson_asset(asset)
            self.assertTrue(chk["ok"], chk["errors"])
        # Each lesson_asset arrives AFTER a lesson_update containing its element_id.
        for idx, (ev, data) in enumerate(events):
            if ev == "lesson_asset":
                eid = data["element_id"]
                seen_before = any(
                    prev_ev == "lesson_update"
                    and any(
                        e.get("id") == eid
                        for b in (prev_data["lesson"].get("beats") or [])
                        for e in (b.get("elements") or [])
                    )
                    for prev_ev, prev_data in events[:idx]
                )
                self.assertTrue(seen_before, f"lesson_asset for {eid} emitted before its lesson_update")
        self.assertEqual(events[-1][0], "swarm_done")
        done = events[-1][1]
        self.assertEqual(done["assets_emitted"], 2)
        self.assertEqual(len(done["asset_ms"]), 2)
        self.assertEqual(res["assets_emitted"], 2)

    def test_existing_src_is_not_dispatched(self):
        import lesson_stream

        gen_calls = []

        def gen(prompt, **kw):
            gen_calls.append(prompt)
            return self._ok_result()

        text = self._two_illustration_ndjson(include_src_on_first=True)
        events = []
        res = lesson_stream.stream_lesson_canvas(
            self._context(),
            lambda ev, d: events.append((ev, d)),
            client=FakeLessonClient(text=text),
            request_id="r-skip-src",
            lesson_id="l-skip-src",
            image_generator=gen,
        )
        self.assertTrue(res["ok"])
        self.assertEqual(len(gen_calls), 1)
        self.assertIn("leaf", gen_calls[0].lower())
        assets = [d for ev, d in events if ev == "lesson_asset"]
        self.assertEqual([a["element_id"] for a in assets], ["il2"])

    def test_offline_mode_suppresses_illustration_dispatch(self):
        from unittest import mock
        import lesson_stream

        gen_calls = []

        def gen(prompt, **kw):
            gen_calls.append(prompt)
            return self._ok_result()

        events = []
        with mock.patch.dict(os.environ, {"HONEYCOMB_CANVAS_OFFLINE": "1"}):
            res = lesson_stream.stream_lesson_canvas(
                self._context(),
                lambda ev, d: events.append((ev, d)),
                client=FakeLessonClient(text=self._two_illustration_ndjson()),
                request_id="r-off-ill",
                lesson_id="l-off-ill",
                image_generator=gen,
            )
        self.assertTrue(res["ok"])
        self.assertEqual(gen_calls, [])
        self.assertNotIn("lesson_asset", [ev for ev, _ in events])
        self.assertEqual(events[-1][1]["assets_emitted"], 0)

    def test_failure_and_timeout_resilience(self):
        import time
        from unittest import mock
        import lesson_stream

        def fail_gen(prompt, **kw):
            if "volcano" in prompt.lower():
                raise RuntimeError("modal down")
            return {"ok": False, "error": "timeout"}

        events = []
        res = lesson_stream.stream_lesson_canvas(
            self._context(),
            lambda ev, d: events.append((ev, d)),
            client=FakeLessonClient(text=self._two_illustration_ndjson()),
            request_id="r-fail-ill",
            lesson_id="l-fail-ill",
            image_generator=fail_gen,
        )
        self.assertTrue(res["ok"])
        self.assertNotIn("lesson_asset", [ev for ev, _ in events])
        self.assertEqual(events[-1][0], "swarm_done")
        self.assertEqual(events[-1][1]["assets_emitted"], 0)

        release = threading.Event()

        def slow_gen(prompt, **kw):
            release.wait(2.0)
            return self._ok_result()

        events_t = []
        t0 = time.monotonic()
        with mock.patch.object(lesson_stream, "_ASSET_WAIT_TIMEOUT_S", 0.1):
            res_t = lesson_stream.stream_lesson_canvas(
                self._context(),
                lambda ev, d: events_t.append((ev, d)),
                client=FakeLessonClient(text=self._two_illustration_ndjson()),
                request_id="r-timeout-ill",
                lesson_id="l-timeout-ill",
                image_generator=slow_gen,
            )
        elapsed = time.monotonic() - t0
        release.set()
        self.assertTrue(res_t["ok"])
        self.assertLess(elapsed, 0.8)
        self.assertEqual(events_t[-1][0], "swarm_done")
        self.assertEqual(events_t[-1][1]["assets_emitted"], 0)

    def test_client_disconnect_aborts_assets_and_prevents_post_disconnect_emit(self):
        import time
        import lesson_stream

        class _Gone(Exception):
            pass

        events = []
        gen_started = threading.Event()
        release = threading.Event()

        def emit(ev, data):
            events.append((ev, data))
            if ev == "lesson_update":
                raise _Gone()

        def slow_gen(prompt, **kw):
            gen_started.set()
            release.wait(2.0)
            return self._ok_result()

        t0 = time.monotonic()
        res = lesson_stream.stream_lesson_canvas(
            self._context(),
            emit,
            client=FakeLessonClient(text=self._two_illustration_ndjson()),
            request_id="r-gone-ill",
            lesson_id="l-gone-ill",
            image_generator=slow_gen,
        )
        elapsed = time.monotonic() - t0
        release.set()
        self.assertFalse(res["ok"])
        self.assertEqual(res["code"], "CLIENT_GONE")
        self.assertFalse(gen_started.is_set(), "disconnect on lesson_update must skip dispatch")
        self.assertLess(elapsed, 0.5)
        self.assertEqual([ev for ev, _ in events], ["lesson_update"])


if __name__ == "__main__":
    unittest.main()
