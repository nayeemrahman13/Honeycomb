"""Offline integration tests for Quick Explain.

Drives the real HTTP/SSE routes on loopback with an injected fake model client
and mocked image generation. No live model, external network, capture, or API
key is used.

Run: python3 -m unittest -q test_lesson_quick_integration
"""
import json
import os
import socket
import threading
import unittest
from unittest import mock

import image_gen
import lesson_contract
import lesson_planner
import lesson_stream
import server
from test_lesson_integration import FakeLessonClient, LessonHTTPTestBase

SOURCE_BLOCKS = [
    {"id": "o1", "text": "The volcano magma chamber feeds the conduit to the surface.", "x": 0.22, "y": 0.38, "w": 0.4, "h": 0.025},
    {"id": "o2", "text": "Pressure builds as magma rises through the conduit.", "x": 0.22, "y": 0.44, "w": 0.42, "h": 0.025},
]
ROUTINE_BLOCKS = [
    {"id": "o1", "text": "The conduit carries magma from the chamber to the surface.", "x": 0.22, "y": 0.38, "w": 0.4, "h": 0.025},
    {"id": "o2", "text": "Pressure builds as magma rises.", "x": 0.22, "y": 0.44, "w": 0.42, "h": 0.025},
]
SOURCE_IDS = [b["id"] for b in SOURCE_BLOCKS]
CROP_RECT = {"x": 0.2, "y": 0.35, "w": 0.5, "h": 0.15}

QUICK_RECORDS = "\n".join([
    json.dumps({"subject": "Volcano conduit", "depth": "simple",
                "anchor": "o1", "expandable": []}),
    json.dumps({"id": "b1", "caption": "The conduit is the passage from the chamber to the crater.",
                "basis": "source", "sources": ["o1"],
                "elements": [{"t": "text", "id": "w1",
                              "text": "chamber -> conduit -> crater", "style": "ink"}]}),
])
QUICK_BEAT = json.loads(QUICK_RECORDS.splitlines()[1])
VALID_QUICK_LESSON = {
    "v": 2, "subject": "Volcano conduit", "depth": "simple", "anchor": "selection",
    "beats": [QUICK_BEAT],
}

ILLUSTRATION_THEN_TEXT = "\n".join([
    json.dumps({"subject": "Volcano cutaway", "depth": "relationship", "anchor": "o1"}),
    json.dumps({"id": "b1", "caption": "Magma rises through the vent.",
                "basis": "illustration", "sources": ["o1"],
                "elements": [{"t": "illustration", "id": "il1",
                              "prompt": "Cross-section cutaway of a volcano",
                              "style": "cutaway", "aspect": "4:3", "alt": "Volcano"}]}),
    json.dumps({"id": "b2", "caption": "The conduit connects chamber to surface.",
                "basis": "source", "sources": ["o1"],
                "elements": [{"t": "text", "id": "w2",
                              "text": "chamber -> conduit -> crater", "style": "ink"}]}),
])
ALL_ILLUSTRATION = "\n".join([
    json.dumps({"subject": "Volcano cutaway", "depth": "relationship", "anchor": "o1"}),
    json.dumps({"id": "b1", "caption": "Magma rises through the vent.",
                "basis": "illustration", "sources": ["o1"],
                "elements": [{"t": "illustration", "id": "il1",
                              "prompt": "Cross-section cutaway of a volcano",
                              "style": "cutaway", "aspect": "4:3"}]}),
])


class QuickExplainIntegrationTest(LessonHTTPTestBase):
    source_blocks = SOURCE_BLOCKS
    crop_rect = CROP_RECT

    def setUp(self):
        super().setUp()
        self.client = FakeLessonClient(text=QUICK_RECORDS)
        self.gen_calls = []

    # ---------- helpers ----------
    def _enable_quick(self):
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"

    def _fake_gen(self, prompt, **kw):
        self.gen_calls.append(prompt)
        return {"ok": True, "data_url": "data:image/webp;base64,QQ==",
                "width": 640, "height": 480, "elapsed_ms": 1.0, "cached": False}

    def _capture_contexts(self, fn):
        contexts = []
        orig = server._get_lesson_client

        def _wrapped(ctx):
            contexts.append(ctx)
            return self.client

        server._get_lesson_client = _wrapped
        try:
            result = fn()
        finally:
            server._get_lesson_client = orig
        return result, contexts

    def _quick_ctx(self, blocks=SOURCE_BLOCKS, quick=True):
        return lesson_planner.build_lesson_context(
            kind="circle", question="", blocks=blocks,
            selection={"crop": CROP_RECT, "ocr_blocks": blocks,
                       "verified": True, "prompt": ""},
            flags={"quick_explain": True} if quick else {},
        )

    def _assert_quick_stream(self, events, request_id, source_ids=SOURCE_IDS):
        names = [e[0] for e in events]
        self.assertEqual(names[-1], "swarm_done")
        self.assertEqual(names.count("swarm_done"), 1)
        self.assertNotIn("lesson_asset", names)
        updates = [d for ev, d in events if ev == "lesson_update"]
        self.assertGreaterEqual(len(updates), 1)
        self.assertEqual([u["rev"] for u in updates], list(range(1, len(updates) + 1)))
        self.assertEqual([u["final"] for u in updates].count(True), 1)
        self.assertTrue(updates[-1]["final"])
        for u in updates:
            chk = lesson_contract.validate_lesson_update(
                u, source_ids=source_ids, verified_crop=True
            )
            self.assertTrue(chk["ok"], chk["errors"])
            self.assertEqual(len(u["lesson"]["beats"]), 1)
            for elem in u["lesson"]["beats"][0]["elements"]:
                self.assertNotEqual(elem.get("t"), "illustration")
                self.assertNotIn("src", elem)
        done = events[-1][1]
        self.assertTrue(done.get("ok"))
        self.assertEqual(done.get("mode"), "lesson")
        self.assertEqual(done.get("request_id"), request_id)
        self.assertEqual(done.get("assets_emitted"), 0)
        return updates, done

    # ---------- capability / negotiation ----------
    def test_health_advertises_quick_only_with_flag_and_v2(self):
        def health():
            return json.loads(self._req("GET", "/api/health")[1])

        self.assertNotIn("quick_explain", health())
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"
        self.assertNotIn("quick_explain", health())
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        self.assertTrue(health()["quick_explain"])
        os.environ.pop("HONEYCOMB_CANVAS_V2")
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        self.assertTrue(health()["quick_explain"])

    def test_quick_negotiation_requires_v2_circle_and_explicit_boolean(self):
        self._enable_quick()
        server._CANVAS_CLIENT_OVERRIDE = self.client

        def _run():
            out = []
            cases = [
                ("r-q-true", "sess-q-true", {"quick_explain": True}),
                ("r-q-absent", "sess-q-absent", {}),
                ("r-q-false", "sess-q-false", {"quick_explain": False}),
                ("r-q-int", "sess-q-int", {"quick_explain": 1}),
                ("r-q-str", "sess-q-str", {"quick_explain": "true"}),
            ]
            for rid, sess, extra in cases:
                out.append(self._req("POST", "/api/explain-region",
                                     self._region_payload(request_id=rid, session_id=sess, **extra)))
            out.append(self._req("POST", "/api/explain-screen", {
                "canvas_v": 2, "request_id": "r-q-screen", "session_id": "sess-q-screen",
                "ocr_blocks": SOURCE_BLOCKS, "question": "Explain", "quick_explain": True,
            }))
            out.append(self._req("POST", "/api/explain-screen", {
                "canvas_v": 2, "request_id": "r-q-follow", "session_id": "sess-q-true",
                "followup": True, "question": "Why does it rise?",
                "blocks": SOURCE_BLOCKS, "quick_explain": True,
                "prior_request_id": "r-q-true",
            }))
            return out

        results, contexts = self._capture_contexts(_run)
        self.assertTrue(all(resp.status == 200 for resp, _ in results))
        first = contexts[0]
        self.assertEqual(first["kind"], "circle")
        self.assertIs(first["flags"].get("quick_explain"), True)
        self.assertTrue(lesson_planner.quick_explain_enabled(first))
        self.assertEqual(lesson_planner.quick_output_token_cap(first),
                         lesson_planner.QUICK_GEOMETRY_MAX_OUTPUT_TOKENS)
        for ctx in contexts[1:]:
            self.assertNotIn("quick_explain", ctx.get("flags") or {})
            self.assertFalse(lesson_planner.quick_explain_enabled(ctx))

    def test_quick_payload_ignored_when_flag_off_or_v2_off(self):
        # Flag off: v2 full path unchanged, illustrations still dispatched.
        os.environ["HONEYCOMB_CANVAS_V2"] = "1"
        server._CANVAS_CLIENT_OVERRIDE = FakeLessonClient(text=ILLUSTRATION_THEN_TEXT)
        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration", side_effect=self._fake_gen):
            resp, raw = self._req("POST", "/api/explain-region",
                                  self._region_payload(request_id="r-off", quick_explain=True))
        self.assertEqual(resp.status, 200)
        names = [e[0] for e in self._sse(raw)]
        self.assertIn("lesson_asset", names)
        self.assertEqual(len(self.gen_calls), 1)

        # v2 off: Quick is not a lesson path at all (legacy region swarm).
        os.environ.pop("HONEYCOMB_CANVAS_V2", None)
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-no-v2", quick_explain=True))
        self.assertEqual(resp.status, 200)
        names = [e[0] for e in self._sse(raw)]
        self.assertIn("card", names)
        self.assertNotIn("lesson_update", names)

    # ---------- client cap ----------
    def test_quick_client_cap_by_representation_and_override_kept(self):
        sentinel = object()
        server._get_nexus = lambda: sentinel
        routine = self._quick_ctx(blocks=ROUTINE_BLOCKS)
        geometry = self._quick_ctx(blocks=SOURCE_BLOCKS)
        self.assertNotIn(lesson_planner._representation_spec(routine)["kind"],
                         lesson_planner._QUICK_GEOMETRY_KINDS)
        self.assertIn(lesson_planner._representation_spec(geometry)["kind"],
                      lesson_planner._QUICK_GEOMETRY_KINDS)
        self.assertEqual(server._get_lesson_client(routine).max_tokens,
                         lesson_planner.QUICK_MAX_OUTPUT_TOKENS)
        client = server._get_lesson_client(geometry)
        self.assertEqual(client.max_tokens, lesson_planner.QUICK_GEOMETRY_MAX_OUTPUT_TOKENS)
        self.assertIs(client.nexus, sentinel)
        self.assertLess(lesson_planner.QUICK_MAX_OUTPUT_TOKENS,
                        lesson_planner.MAX_OUTPUT_TOKENS)
        self.assertEqual(server._get_lesson_client(self._quick_ctx(quick=False)).max_tokens,
                         lesson_planner.MAX_OUTPUT_TOKENS)
        # Mock overrides are preserved untouched (no wrapping/capping).
        server._CANVAS_CLIENT_OVERRIDE = self.client
        self.assertIs(server._get_lesson_client(geometry), self.client)

    @mock.patch.dict(os.environ, HONEYCOMB_ADAPTIVE_THINKING="1", HONEYCOMB_QUICK_WRITER="brief")
    @mock.patch.object(server.inference, "PROVIDER", "modal")
    def test_adaptive_budget_and_health(self):
        self._enable_quick()
        server._get_nexus = lambda: object()
        ctx = self._quick_ctx()
        ctx["flags"]["quick_writer"] = "brief"
        ctx["question"] = "Derive the velocity from the limit."
        self.assertTrue(json.loads(self._req("GET", "/api/health")[1])["adaptive_thinking"])

        def budget():
            req = server._get_lesson_client(ctx).build_request([])
            return req["reasoning_effort"], req["max_tokens"]

        self.assertEqual(budget(), ("low", 1500))
        with mock.patch.object(server.inference, "PROVIDER", "nexus"):
            self.assertEqual(budget(), ("none", 450))
        with mock.patch.dict(os.environ, HONEYCOMB_ADAPTIVE_THINKING="0"):
            self.assertEqual(budget(), ("none", 450))
            self.assertNotIn("adaptive_thinking", json.loads(self._req("GET", "/api/health")[1]))
        ctx["question"] = "What does current mean?"
        self.assertEqual(budget(), ("none", 450))
        ctx["question"] = "Prove the identity"
        ctx["followup"] = True
        self.assertEqual(budget(), ("none", lesson_planner.MAX_OUTPUT_TOKENS))
        ctx["followup"] = False
        ctx["flags"]["quick_writer"] = "direct"
        self.assertEqual(budget(), ("none", lesson_planner.quick_output_token_cap(ctx)))

    def test_adaptive_uses_selection_and_reader_intent(self):
        ctx = self._quick_ctx()
        ctx["flags"]["quick_writer"] = "brief"
        ctx["blocks"] = [dict(SOURCE_BLOCKS[0], text="Prove the identity")]
        for text, question, expected in [
            ("current", "", False),
            ("Prove the identity", "What does prove mean?", False),
            ("10 parts", "Given a flag, how likely is a fault?", True),
            ("Prove the identity", "", True),
            ("Rae ate 1/3 and Ali ate 1/4.", "Who ate more?", False),
            ("A held 8 and B held 4.", "What does more mean?", False),
            ("The revolt followed.", "Which event caused it?", False),
            ("Some parts fail.", "How likely is a fault?", False),
            ("Walk three east and four north.", "How far apart?", False),
            ("Calculate the charge.", "What does charge mean?", False),
        ]:
            with self.subTest(text=text, question=question):
                ctx["selection"]["ocr_blocks"] = [dict(SOURCE_BLOCKS[0], text=text)]
                ctx["question"] = question
                self.assertEqual(lesson_planner.quick_needs_reasoning(ctx), expected)

    # ---------- stream guarantees ----------
    def test_quick_stream_never_dispatches_images_even_malicious(self):
        self._enable_quick()
        server._CANVAS_CLIENT_OVERRIDE = FakeLessonClient(text=ILLUSTRATION_THEN_TEXT)
        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration", side_effect=self._fake_gen):
            resp, raw = self._req("POST", "/api/explain-region",
                                  self._region_payload(request_id="r-q-ill", quick_explain=True))
        self.assertEqual(resp.status, 200)
        updates, _ = self._assert_quick_stream(self._sse(raw), "r-q-ill")
        self.assertEqual(self.gen_calls, [])
        self.assertEqual(updates[-1]["lesson"]["beats"][0]["id"], "b2")

    def test_quick_all_illustration_upstream_gives_planner_fallback(self):
        self._enable_quick()
        server._CANVAS_CLIENT_OVERRIDE = FakeLessonClient(text=ALL_ILLUSTRATION)
        with mock.patch.object(image_gen, "is_configured", return_value=True), \
                mock.patch.object(image_gen, "generate_illustration", side_effect=self._fake_gen):
            resp, raw = self._req("POST", "/api/explain-region",
                                  self._region_payload(request_id="r-q-allill",
                                                       session_id="sess-q-allill",
                                                       quick_explain=True))
        self.assertEqual(resp.status, 200)
        updates, _ = self._assert_quick_stream(self._sse(raw), "r-q-allill")
        self.assertEqual(self.gen_calls, [])
        final_lesson = updates[-1]["lesson"]
        self.assertEqual(final_lesson["beats"][0]["elements"][0]["t"], "text")
        self.assertTrue(final_lesson["beats"][0]["caption"])
        prior, status = server._CANVAS_SESSIONS.get_prior("sess-q-allill")
        self.assertEqual(status, "ok")
        self.assertEqual(prior["subject"], final_lesson["subject"])
        self.assertEqual(prior["beats"][0]["caption"], final_lesson["beats"][0]["caption"])

    def test_quick_direct_stream_rejects_malformed_envelopes(self):
        ctx = self._quick_ctx()

        def _run(planner_impl):
            events = []
            with mock.patch.object(lesson_planner, "stream_lesson", side_effect=planner_impl):
                res = lesson_stream.stream_lesson_canvas(
                    ctx, lambda ev, data: events.append((ev, data)),
                    client=FakeLessonClient(), request_id="r-direct-q",
                    lesson_id="l-direct-q", image_generator=self._fake_gen,
                )
            return res, events

        def _rejecting(returned, prefix=None):
            def _impl(client, ctx_, on_prefix, usage=None):
                if prefix is not None:
                    on_prefix(prefix)
                return returned
            return _impl

        raster_lesson = dict(VALID_QUICK_LESSON, beats=[{
            "id": "b1", "caption": "Magma rises.",
            "basis": "illustration", "sources": ["o1"],
            "elements": [{"t": "illustration", "id": "il1", "prompt": "volcano",
                          "style": "cutaway", "aspect": "4:3"}],
        }])
        extra_beat = dict(VALID_QUICK_LESSON,
                          beats=[QUICK_BEAT, dict(QUICK_BEAT, id="b2")])

        for returned in (raster_lesson, extra_beat):
            res, events = _run(_rejecting(returned))
            self.assertTrue(res["ok"])
            self.assertEqual(self.gen_calls, [])
            self.assertNotIn("lesson_asset", [ev for ev, _ in events])
            updates = [d for ev, d in events if ev == "lesson_update"]
            self.assertEqual(len(updates), 1)
            self.assertEqual(updates[0]["lesson"]["subject"], "Try again")
            self.assertEqual(updates[0]["lesson"]["beats"][0]["elements"][0]["t"], "text")
            chk = lesson_contract.validate_lesson_update(
                updates[0], source_ids=SOURCE_IDS, verified_crop=True)
            self.assertTrue(chk["ok"], chk["errors"])

        # Valid prefix + broken final: keep the last valid partial as final,
        # never a final preview, and dispatch no images.
        res, events = _run(_rejecting(extra_beat, prefix=VALID_QUICK_LESSON))
        self.assertTrue(res["ok"])
        self.assertEqual(self.gen_calls, [])
        self.assertNotIn("lesson_asset", [ev for ev, _ in events])
        updates = [d for ev, d in events if ev == "lesson_update"]
        self.assertEqual(len(updates), 2)
        self.assertFalse(updates[0]["final"])
        self.assertTrue(updates[1]["final"])
        self.assertEqual(updates[1]["phase"], "partial")
        self.assertEqual(updates[1]["lesson"]["beats"][0]["id"], "b1")

    # ---------- crop + prior + clear ----------
    def test_quick_crop_capture_followup_prior_and_clear(self):
        self._enable_quick()
        server._CANVAS_CLIENT_OVERRIDE = self.client
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-q-crop",
                                                   session_id="sess-q-crop",
                                                   ocr_blocks=[], ocr_text="",
                                                   quick_explain=True))
        self.assertEqual(resp.status, 200)
        updates, _ = self._assert_quick_stream(self._sse(raw), "r-q-crop", source_ids=[])
        final_lesson = updates[-1]["lesson"]
        parts = self.client.messages[1]["content"]
        images = [p for p in parts if p.get("type") == "image_url"]
        self.assertEqual(len(images), 1)
        self.assertEqual(images[0]["image_url"]["url"], "data:image/jpeg;base64,ZmFrZQ==")
        payload = json.loads(parts[0]["text"])
        self.assertTrue(payload["flags"]["has_crop_image"])
        self.assertEqual(self.client.calls, 1)
        prior, status = server._CANVAS_SESSIONS.get_prior("sess-q-crop")
        self.assertEqual(status, "ok")
        self.assertEqual(prior["subject"], final_lesson["subject"])
        self.assertEqual(prior["request_id"], "r-q-crop")

        def _follow():
            return self._req("POST", "/api/explain-screen", {
                "canvas_v": 2, "request_id": "r-q-follow2", "session_id": "sess-q-crop",
                "followup": True, "question": "Which way does it move?",
                "blocks": SOURCE_BLOCKS, "params": {"pressure": 3},
                "prior_request_id": "r-q-crop", "quick_explain": True,
            })

        (resp, raw), contexts = self._capture_contexts(_follow)
        self.assertEqual(resp.status, 200)
        self.assertNotIn("quick_explain", contexts[0].get("flags") or {})
        follow_payload = json.loads(self.client.messages[1]["content"])
        self.assertTrue(follow_payload["prior"]["beats"])
        self.assertEqual(follow_payload["prior"]["params"].get("pressure"), 3)

        resp, raw = self._req("POST", "/api/context/clear", {"session_id": "sess-q-crop"})
        self.assertEqual(resp.status, 200)
        resp, raw = self._req("POST", "/api/explain-screen", {
            "canvas_v": 2, "request_id": "r-q-after-clear", "session_id": "sess-q-crop",
            "followup": True, "question": "why?", "blocks": SOURCE_BLOCKS,
        })
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(raw)["code"], "CONTEXT_MISSING")

    # ---------- cancellation ----------
    def test_quick_disconnect_after_beat_dispatches_no_images_or_prior(self):
        self._enable_quick()
        beat_line = json.dumps(QUICK_BEAT)

        class SlowClient:
            def __init__(self):
                self.release = threading.Event()
                self.finished = threading.Event()

            def stream_json(self, messages, on_delta):
                try:
                    on_delta(beat_line + "\n")
                    self.release.wait(3)
                    on_delta("\n")
                    return beat_line
                finally:
                    self.finished.set()

        client = SlowClient()
        server._CANVAS_CLIENT_OVERRIDE = client
        body = json.dumps(self._region_payload(
            request_id="r-q-gone", session_id="sess-q-gone", quick_explain=True)).encode()
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=5)
        try:
            with mock.patch.object(image_gen, "is_configured", return_value=True), \
                    mock.patch.object(image_gen, "generate_illustration", side_effect=self._fake_gen):
                sock.sendall((
                    "POST /api/explain-region HTTP/1.1\r\nHost: 127.0.0.1:%d\r\nConnection: close\r\n"
                    "Content-Type: application/json\r\nContent-Length: %d\r\n\r\n"
                    % (self.port, len(body))
                ).encode() + body)
                buf = b""
                while b"lesson_update" not in buf:
                    chunk = sock.recv(4096)
                    if not chunk:
                        break
                    buf += chunk
                self.assertIn(b"lesson_update", buf)
        finally:
            sock.close()
            client.release.set()
        self.assertTrue(client.finished.wait(3))
        self.assertEqual(self.gen_calls, [])
        _, status = server._CANVAS_SESSIONS.get_prior("sess-q-gone")
        self.assertNotEqual(status, "ok")

    # ---------- offline local planner ----------
    def test_quick_offline_local_lesson_is_single_beat(self):
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"
        resp, raw = self._req("POST", "/api/explain-region",
                              self._region_payload(request_id="r-q-offline",
                                                   quick_explain=True))
        self.assertEqual(resp.status, 200)
        updates, done = self._assert_quick_stream(self._sse(raw), "r-q-offline")
        self.assertEqual(done.get("model_requests"), 0)
        self.assertEqual(len(updates[-1]["lesson"]["beats"]), 1)


if __name__ == "__main__":
    unittest.main()
