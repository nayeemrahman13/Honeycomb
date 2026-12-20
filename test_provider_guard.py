"""Tests for the opt-in provider attempt guard and reader-friendly stream errors."""
import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import patch

import rich_nexus
import swarm_engine
from rich_nexus import ProviderAttemptBlocked, ProviderAttemptGuard, RichNexus


class FakeResponse:
    def __init__(self, status, body=b"", headers=None, records=None):
        self.status = status
        self._body = body
        self._pos = 0
        self.headers = headers or {}
        self._records = records or []

    def read(self, n=-1):
        if n is None or n < 0:
            data = self._body[self._pos:]
            self._pos = len(self._body)
            return data
        data = self._body[self._pos:self._pos + n]
        self._pos += len(data)
        return data

    def readline(self):
        if self._records:
            return self._records.pop(0)
        return b""


class FakeConn:
    def __init__(self, responses, raise_on_request=None):
        self._responses = list(responses)
        self._raise_on_request = raise_on_request
        self.requests = []
        self.closed = False

    def request(self, method, path, body, headers):
        self.requests.append((method, path))
        if self._raise_on_request is not None:
            raise self._raise_on_request

    def getresponse(self):
        return self._responses.pop(0)

    def close(self):
        self.closed = True


def make_client(responses, guard):
    client = RichNexus("test-key", attempt_guard=guard)
    conns = []

    def new_conn():
        conn = FakeConn(responses)
        conns.append(conn)
        return conn

    client._new_conn = new_conn
    return client, conns


class ProviderAttemptGuardTests(unittest.TestCase):
    def test_disabled_by_default(self):
        guard = ProviderAttemptGuard(0)
        self.assertFalse(guard.enabled)
        self.assertIsNone(guard.before_send())
        self.assertTrue(guard.allows_retry())
        events = guard.events()
        self.assertEqual(events["used"], 0)
        self.assertFalse(events["enabled"])

    def test_first_429_stops_all_retries_and_further_sends(self):
        guard = ProviderAttemptGuard(6, clock=iter([1.0, 2.0, 3.0]).__next__)
        client, conns = make_client([FakeResponse(429, b'{"error":"rate limited"}')], guard)
        with self.assertRaises(RuntimeError) as ctx:
            list(client.stream_post(b"{}"))
        self.assertIn("429", str(ctx.exception))
        # Exactly ONE upstream send: the guard refused the built-in retry.
        self.assertEqual(len(conns), 1)
        self.assertEqual(len(conns[0].requests), 1)
        events = guard.events()
        self.assertEqual(events["used"], 1)
        self.assertEqual(events["stopped_reason"], "HTTP 429")
        self.assertEqual(events["attempts"][0]["status"], 429)
        self.assertIsNotNone(events["attempts"][0]["sent_at"])
        self.assertIsNotNone(events["attempts"][0]["finished_at"])
        # Any later request is refused BEFORE touching the network.
        with self.assertRaises(ProviderAttemptBlocked):
            list(client.stream_post(b"{}"))
        self.assertEqual(guard.events()["used"], 1)

    def test_budget_is_counted_before_each_send(self):
        guard = ProviderAttemptGuard(2)
        for _ in range(2):
            client, _conns = make_client([FakeResponse(500)], guard)
            with self.assertRaises(RuntimeError) as ctx:
                list(client.stream_post(b"{}"))
            self.assertIn("500", str(ctx.exception))
        self.assertEqual(guard.events()["used"], 2)
        self.assertEqual([a["attempt"] for a in guard.events()["attempts"]], [1, 2])
        client3, conns3 = make_client([FakeResponse(200, b"{}")], guard)
        with self.assertRaises(ProviderAttemptBlocked):
            list(client3.stream_post(b"{}"))
        self.assertEqual(guard.events()["used"], 2)
        self.assertEqual(len(conns3), 0, "refused BEFORE touching the network")

    def test_quota_403_body_stops_sends(self):
        guard = ProviderAttemptGuard(6)
        client, _ = make_client([FakeResponse(403, b'{"error":"quota exceeded"}')], guard)
        with self.assertRaises(RuntimeError):
            list(client.stream_post(b"{}"))
        self.assertEqual(guard.events()["stopped_reason"], "HTTP 403")
        self.assertEqual(guard.events()["used"], 1)

    def test_successful_stream_records_status_and_yields_records(self):
        guard = ProviderAttemptGuard(6)
        body = [b'data: {"a":1}\n', b"\n", b"data: [DONE]\n", b"\n"]
        client, conns = make_client([FakeResponse(200, records=body)], guard)
        out = list(client.stream_post(b"{}"))
        self.assertEqual(out, ['{"a":1}'])
        events = guard.events()
        self.assertEqual(events["used"], 1)
        self.assertEqual(events["attempts"][0]["status"], 200)
        self.assertIsNone(events["stopped_reason"])

    def test_non_stream_post_obeys_the_same_guard(self):
        guard = ProviderAttemptGuard(1)
        client, conns = make_client([FakeResponse(429, b"slow down"), FakeResponse(200, b"{}")], guard)
        with self.assertRaises(RuntimeError):
            client._post(b"{}")
        self.assertEqual(len(conns), 1)
        self.assertEqual(guard.events()["used"], 1)

    def test_enabled_guard_never_retries_503(self):
        # One deliberate action = one upstream send, even for a 503.
        guard = ProviderAttemptGuard(6)
        client, conns = make_client([FakeResponse(503), FakeResponse(200, b"{}")], guard)
        with self.assertRaises(RuntimeError) as ctx:
            list(client.stream_post(b"{}"))
        self.assertIn("503", str(ctx.exception))
        self.assertEqual(guard.events()["used"], 1)
        self.assertEqual(len(conns), 1)
        # Same on the buffered path.
        guard2 = ProviderAttemptGuard(6)
        client2, conns2 = make_client([FakeResponse(503), FakeResponse(200, b"{}")], guard2)
        with self.assertRaises(RuntimeError):
            client2._post(b"{}")
        self.assertEqual(guard2.events()["used"], 1)
        self.assertEqual(len(conns2), 1)

    def test_enabled_guard_never_retries_connection_errors(self):
        guard = ProviderAttemptGuard(6)
        client, conns = make_client([], guard)
        calls = {"n": 0}

        def new_conn():
            calls["n"] += 1
            conn = FakeConn([FakeResponse(200, b"{}")], raise_on_request=OSError("connection reset"))
            conns.append(conn)
            return conn

        client._new_conn = new_conn
        with self.assertRaises(OSError):
            list(client.stream_post(b"{}"))
        self.assertEqual(calls["n"], 1)
        events = guard.events()
        self.assertEqual(events["used"], 1)
        self.assertIn("OSError", events["attempts"][0]["error"])

    def test_disabled_guard_keeps_the_original_retry_behavior(self):
        guard = ProviderAttemptGuard(0)
        client = RichNexus("test-key", attempt_guard=guard)
        seq = [[FakeResponse(503)], [FakeResponse(200, records=[b'data: {"ok":1}\n', b"\n"])]]
        conns = []

        def new_conn():
            conn = FakeConn(seq.pop(0))
            conns.append(conn)
            return conn

        client._new_conn = new_conn
        out = list(client.stream_post(b"{}"))
        self.assertEqual(out, ['{"ok":1}'])
        self.assertEqual(len(conns), 2, "disabled guard keeps the baseline retry")
        self.assertEqual(guard.events()["used"], 0)
        # No guard given but env unset -> disabled default guard, retry works.
        self.assertFalse(client.attempt_guard.enabled)

    def test_stream_completion_timestamp_is_recorded(self):
        ticks = iter([10.0, 11.0, 12.5]).__next__
        guard = ProviderAttemptGuard(6, clock=ticks)
        client, _ = make_client([FakeResponse(200, records=[b'data: {"a":1}\n', b"\n"])], guard)
        list(client.stream_post(b"{}"))
        rec = guard.events()["attempts"][0]
        self.assertEqual(rec["sent_at"], 10.0)
        self.assertEqual(rec["finished_at"], 11.0)
        self.assertEqual(rec["stream_finished_at"], 12.5)

    def test_default_guard_is_process_wide_and_env_configured(self):
        with patch.dict("os.environ", {"HONEYCOMB_PROVIDER_ATTEMPT_LIMIT": "3"}):
            with patch.object(rich_nexus, "_DEFAULT_GUARD", None):
                g1 = rich_nexus.default_attempt_guard()
                g2 = rich_nexus.default_attempt_guard()
                self.assertIs(g1, g2)
                self.assertTrue(g1.enabled)
                self.assertEqual(g1.max_attempts, 3)
                # A plain RichNexus (as used by ask.py/decision.py) shares it.
                c1 = RichNexus("test-key")
                c2 = RichNexus("test-key")
                self.assertIs(c1.attempt_guard, g1)
                self.assertIs(c2.attempt_guard, g1)
        with patch.object(rich_nexus, "_DEFAULT_GUARD", None):
            with patch.dict("os.environ", {"HONEYCOMB_PROVIDER_ATTEMPT_LIMIT": ""}):
                self.assertFalse(rich_nexus.default_attempt_guard().enabled)

    def test_decision_direct_chat_obeys_the_default_guard(self):
        import decision
        # (guard scope) -- see also test_server_stream_records_stream_end below
        guard = ProviderAttemptGuard(1)
        conn = FakeConn([FakeResponse(200, b'{"choices":[]}')])
        with patch.object(rich_nexus, "_DEFAULT_GUARD", guard):
            with patch.object(decision.http.client, "HTTPSConnection", lambda *a, **k: conn):
                decision._fireworks_chat("k", [{"role": "user", "content": "hi"}])
                self.assertEqual(guard.events()["used"], 1)
                with self.assertRaises(ProviderAttemptBlocked):
                    decision._fireworks_chat("k", [{"role": "user", "content": "hi"}])
        self.assertEqual(guard.events()["used"], 1)


class FriendlyLessonErrorTests(unittest.TestCase):
    class OkClient:
        pass

    def _run(self, client):
        events = []

        def emit(ev, data):
            events.append((ev, data))

        result = swarm_engine.stream_lesson_canvas(
            {"blocks": [], "question": ""}, emit, client=client,
            request_id="req-1", lesson_id="les-1",
        )
        return result, events

    def test_unexpected_internal_error_shows_recovery_text_and_keeps_detail_local(self):
        # Make the planner raise an unexpected TypeError (no .code/.message).
        def boom(*args, **kwargs):
            raise TypeError("unsupported operand type(s)")

        with patch("lesson_planner.stream_lesson", side_effect=boom):
            err = io.StringIO()
            with redirect_stderr(err):
                result, events = self._run(self.OkClient())
        error_events = [d for ev, d in events if ev == "error"]
        self.assertEqual(len(error_events), 1)
        payload = error_events[0]
        self.assertEqual(payload["code"], "LESSON_ERROR")
        # Reader-facing message is a short recovery action, not a Python type.
        self.assertNotIn("TypeError", payload["error"])
        self.assertIn("Circle the part again", payload["error"])
        # Diagnostic detail is preserved in the payload and on stderr.
        self.assertIn("TypeError", payload["detail"])
        self.assertIn("TypeError", err.getvalue())
        self.assertEqual(result["detail"], payload["detail"])


class SwarmClientGuardTests(unittest.TestCase):
    def _client(self, guard, new_conn):
        import swarm_engine
        c = swarm_engine.SwarmNexusClient(key="test-key")
        c._guard = guard
        c._new_conn = new_conn
        return c

    def test_swarm_client_uses_shared_default_guard(self):
        import swarm_engine
        g = ProviderAttemptGuard(3)
        with patch.object(rich_nexus, "_DEFAULT_GUARD", g):
            c = swarm_engine.SwarmNexusClient(key="test-key")
            self.assertIs(c._guard, g)

    def test_swarm_post_429_single_send_then_refused(self):
        guard = ProviderAttemptGuard(6)
        conns = []

        def new_conn():
            conn = FakeConn([FakeResponse(429, b'{"error":"quota"}')])
            conns.append(conn)
            return conn

        c = self._client(guard, new_conn)
        with self.assertRaises(RuntimeError):
            c._post(b"{}")
        self.assertEqual(guard.events()["used"], 1)
        self.assertEqual(len(conns), 1)
        with self.assertRaises(ProviderAttemptBlocked):
            c._post(b"{}")
        self.assertEqual(guard.events()["used"], 1)

    def test_swarm_stream_503_single_send_and_refused_next(self):
        guard = ProviderAttemptGuard(1)
        conns = []

        def new_conn():
            conn = FakeConn([FakeResponse(503)])
            conns.append(conn)
            return conn

        c = self._client(guard, new_conn)
        with self.assertRaises(RuntimeError) as ctx:
            c.chat_json_stream([{"role": "user", "content": "hi"}], {"type": "json_object"})
        self.assertIn("503", str(ctx.exception))
        self.assertEqual(guard.events()["used"], 1)
        self.assertEqual(len(conns), 1)
        with self.assertRaises(ProviderAttemptBlocked):
            c.chat_json_stream([{"role": "user", "content": "hi"}], {"type": "json_object"})
        self.assertEqual(guard.events()["used"], 1)


class ServerStreamGuardTests(unittest.TestCase):
    def test_server_stream_records_stream_end_in_shared_ledger(self):
        import server
        guard = ProviderAttemptGuard(6)
        resp = FakeResponse(200, body=b"data: {}\n")
        conn = FakeConn([resp])
        with patch.object(rich_nexus, "_DEFAULT_GUARD", guard):
            with patch.object(server.http.client, "HTTPSConnection", lambda *a, **k: conn):
                c, stream = server._fireworks_stream({"model": "auto"}, "k")
                self.assertEqual(guard.events()["used"], 1)
                rec = guard.events()["attempts"][0]
                self.assertEqual(rec["status"], 200)
                self.assertIsNone(rec["stream_finished_at"])
                chunks = []
                while True:
                    chunk = stream.read(512)
                    if not chunk:
                        break
                    chunks.append(chunk)
                self.assertEqual(b"".join(chunks), b"data: {}\n")
                self.assertIsNotNone(guard.events()["attempts"][0]["stream_finished_at"])
                c.close()


if __name__ == "__main__":
    unittest.main()
