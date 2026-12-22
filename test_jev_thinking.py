import json
import os
import threading
import unittest
from unittest.mock import patch

import jev_thinking as jev
import server
import lesson_planner
from rich_nexus import ProviderAttemptGuard


class JevTests(unittest.TestCase):
    def setUp(self):
        self.guard = ProviderAttemptGuard(20)
        self.payload = dict(question="Explain", blocks=[dict(text="selected", id="private")],
                            flags=dict(has_crop_image=True), prior="private")
        self.ctx = lesson_planner.build_lesson_context(
            question="Prove the identity", selection=dict(verified=True, ocr_blocks=[]),
            flags=dict(quick_explain=True, quick_writer="brief"))

    @patch.dict(os.environ, clear=True)
    @patch("jev_thinking.Path.read_text", return_value='OTHER=ignore\nOPENROUTER_API_KEY="local" # comment')
    def test_project_key_and_environment_precedence(self, read):
        self.assertEqual(jev.api_key(), "local")
        os.environ["OPENROUTER_API_KEY"] = "override"
        self.assertEqual(jev.api_key(), "override")
        read.assert_called_once()

    @patch("jev_thinking.http.client.HTTPSConnection")
    def test_request_and_validation(self, https):
        conn = https.return_value
        r = conn.getresponse.return_value
        r.status = 200
        for p, expected in [(0.1, False), (0.5, None), (0.92, True), (True, None),
                            (2, None), ("1", None), (None, None)]:
            r.read.return_value = json.dumps({"answers": {"reason": {"type": "noul", "noul": p}}})
            self.assertIs(jev.decide(self.payload, "test", self.guard), expected)
        data = json.loads(conn.request.call_args.args[2])
        self.assertEqual(data["state"], dict(question="Explain", selection=["selected"]))
        self.assertEqual(data["model"], jev.MODEL)
        r.read.return_value = "bad"
        self.assertIsNone(jev.decide(self.payload, "test", self.guard))
        r.status = 429
        self.assertIsNone(jev.decide(self.payload, "test", self.guard))
        self.assertTrue(self.guard.stopped_reason)

    @patch("jev_thinking._request")
    def test_deadline_and_no_text(self, request):
        self.assertIsNone(jev.decide(dict(question="?", blocks=[]), "test", self.guard))
        request.assert_not_called()
        gate = threading.Event()
        request.side_effect = lambda *_: .95 if gate.wait(2) else .1
        try:
            with patch.object(jev, "DEADLINE", .02):
                self.assertIsNone(jev.decide(self.payload, "test", self.guard))
        finally:
            gate.set()

    @patch.dict(os.environ, HONEYCOMB_JEV_THINKING="1", OPENROUTER_API_KEY="test",
                HONEYCOMB_QUICK_WRITER="brief", HONEYCOMB_ADAPTIVE_THINKING="1",
                HONEYCOMB_CANVAS_V2="1", HONEYCOMB_QUICK_EXPLAIN="1", HONEYCOMB_CANVAS_OFFLINE="0")
    @patch.object(server.inference, "PROVIDER", "modal")
    @patch.object(server, "_get_nexus", return_value=object())
    @patch.object(jev, "decide")
    def test_routing(self, decide, nexus):
        def effort():
            return server._get_lesson_client(self.ctx).reasoning_effort
        self.ctx["selection"]["ocr_blocks"] = [dict(id="o1", text="Selected passage", x=.1, y=.1, w=.2, h=.1)]
        with patch.dict(server._ROUTE_COUNTS, clear=True):
            for q, expected in [
                ("Prove the identity", "low"),
                ("Derive velocity from the limit", "low"),
                ("What does proof mean here?", "none"),
                ("Define current", "none"),
                ("What is a cell here?", "none"),
                ("Explain simply photosynthesis", "none"),
            ]:
                self.ctx["question"] = q
                self.assertEqual(effort(), expected)
            decide.assert_not_called()
            self.assertEqual(server._ROUTE_COUNTS, {"local_low": 2, "local_none": 4})
            for q in ("What is the total?", "Could it be blue?", "¿Cómo funciona?", ""):
                self.ctx["question"] = q
                decide.return_value = True
                self.assertEqual(effort(), "low")
                decide.assert_called_once()
                decide.reset_mock()
            self.assertEqual(server._ROUTE_COUNTS["jev_low"], 4)
        self.ctx["question"] = "Given a flag, how likely is a fault?"
        decide.return_value = False
        self.assertEqual(effort(), "none")
        decide.return_value = None
        self.assertEqual(effort(), "low")
        self.ctx["question"] = "Explain"
        decide.return_value = True
        self.assertEqual(effort(), "low")
        decide.reset_mock()
        for key in ("OPENROUTER_API_KEY", "HONEYCOMB_JEV_THINKING", "HONEYCOMB_ADAPTIVE_THINKING"):
            with patch.dict(os.environ, {key: ""}):
                self.assertEqual(effort(), "none")
        self.ctx["selection"]["verified"] = False
        self.assertEqual(effort(), "none")
        decide.assert_not_called()
