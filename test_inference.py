import json
import os
from pathlib import Path
import runpy
import unittest
from unittest.mock import patch


class ProviderTests(unittest.TestCase):
    def load(self, provider, host="lens.us-west.modal.direct"):
        config = json.dumps(dict(host=host, key="proxy", model="deepseek"))
        with patch.dict(os.environ, HONEYCOMB_PROVIDER=provider), patch.object(Path, "read_text", return_value=config):
            return runpy.run_module("inference")

    def test_modal_preserves_stream_and_replaces_credentials_and_model(self):
        route = self.load("modal")
        self.assertEqual(route["api_key"]("nexus-key"), "proxy")
        self.assertEqual(route["PATH"], "/v1/chat/completions")
        body = route["chat_body"](b'{"model":"auto","stream":true,"messages":[]}')
        self.assertEqual(json.loads(body), dict(model="deepseek", stream=True, messages=[]))

    def test_reject_unexpected_host_and_provider(self):
        with self.assertRaises(ValueError):
            self.load("modal", "lens.us-west.modal.direct.example.org")
        with self.assertRaises(ValueError):
            self.load("modla")

    def test_nexus_preserves_body_and_key(self):
        route = self.load("nexus")
        self.assertEqual(route["api_key"]("original"), "original")
        self.assertEqual(route["chat_body"](b'{}'), b'{}')
