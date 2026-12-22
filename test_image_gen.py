"""Unit tests for the pure-stdlib Honeycomb Modal image client (image_gen.py)."""

from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import urllib.error

import image_gen

_SAMPLE_WEBP_BYTES = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00fake-webp-data"
_SAMPLE_B64 = base64.b64encode(_SAMPLE_WEBP_BYTES).decode("ascii")


class _FakeHTTPResponse:
    def __init__(self, body: bytes):
        self._buf = io.BytesIO(body)

    def read(self) -> bytes:
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _ok_payload(**overrides) -> bytes:
    payload = {
        "ok": True,
        "mime": "image/webp",
        "b64": _SAMPLE_B64,
        "width": 640,
        "height": 480,
        "elapsed_ms": 1234.5,
        "model": "FLUX.1-schnell",
    }
    payload.update(overrides)
    return json.dumps(payload).encode("utf-8")


class ImageGenTestBase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.config_path = self.tmp / "modal_image.json"
        self.cache_dir = self.tmp / "cache"

        self._orig_config = image_gen.CONFIG_PATH
        self._orig_cache = image_gen.CACHE_DIR
        image_gen.CONFIG_PATH = self.config_path
        image_gen.CACHE_DIR = self.cache_dir
        with image_gen._cache_lock:
            image_gen._memory_cache.clear()

        self._env_patch = mock.patch.dict(
            os.environ,
            {},
            clear=False,
        )
        self._env_patch.start()
        for key in (
            "HONEYCOMB_IMAGE_ENDPOINT",
            "HONEYCOMB_IMAGE_TOKEN",
            "HONEYCOMB_CANVAS_OFFLINE",
        ):
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        self._env_patch.stop()
        image_gen.CONFIG_PATH = self._orig_config
        image_gen.CACHE_DIR = self._orig_cache
        with image_gen._cache_lock:
            image_gen._memory_cache.clear()
        self._tmpdir.cleanup()


class UrlValidationTests(ImageGenTestBase):
    def test_accepts_modal_run_and_modal_direct_https(self) -> None:
        valid = [
            "https://workspace--honeycomb-image-gen-generate.modal.run",
            "https://workspace--honeycomb-image-gen-generate.modal.run/",
            "https://a1-b2.c3.modal.direct/generate",
            "https://sub.host.modal.run:443/api",
        ]
        for url in valid:
            with self.subTest(url=url):
                os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = url
                self.assertTrue(image_gen.is_configured())
                self.assertEqual(image_gen.provider_name(), "modal")

    def test_rejects_non_https_and_non_modal_hosts(self) -> None:
        invalid = [
            "http://workspace--app.modal.run",
            "https://localhost/generate",
            "https://localhost:8443/generate",
            "https://127.0.0.1/generate",
            "https://169.254.169.254/latest/meta-data",
            "https://[::1]/generate",
            "https://modal.run/generate",
            "https://modal.direct/generate",
            "https://evil.com/workspace.modal.run",
            "https://workspace.modal.run.evil.com/",
            "https://user:pass@workspace.modal.run/",
            "https://workspace.modal.run:8080/",
            "file:///etc/passwd",
            "https://workspace.modal.run\nX-Injected: 1",
            "",
        ]
        for url in invalid:
            with self.subTest(url=url):
                os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = url
                self.assertFalse(image_gen.is_configured())
                self.assertEqual(image_gen.provider_name(), "none")

    def test_reads_config_file_when_env_unset(self) -> None:
        self.assertFalse(image_gen.is_configured())
        self.assertEqual(image_gen.provider_name(), "none")
        self.config_path.write_text(
            json.dumps(
                {
                    "url": "https://user--honeycomb-img.modal.run",
                    "provider": "modal",
                    "model": "FLUX.1-schnell",
                }
            ),
            encoding="utf-8",
        )
        self.assertTrue(image_gen.is_configured())
        self.assertEqual(image_gen.provider_name(), "modal")

    def test_env_overrides_config_file(self) -> None:
        self.config_path.write_text(
            json.dumps(
                {
                    "url": "https://user--config.modal.run",
                    "provider": "modal",
                }
            ),
            encoding="utf-8",
        )
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://evil.example.com/hook"
        self.assertFalse(image_gen.is_configured())

    def test_reject_redirect_handler_blocks_redirects(self) -> None:
        handler = image_gen._RejectRedirectHandler()
        req = mock.Mock(full_url="https://user--app.modal.run")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            handler.redirect_request(
                req, None, 302, "Found", {}, "https://evil.example.com"
            )
        self.assertEqual(ctx.exception.code, 302)


class StyledPromptTests(ImageGenTestBase):
    def test_all_styles_and_both_tones_include_anti_text_directive(self) -> None:
        styles = ("editorial_ink", "watercolor", "cutaway", "chalkboard", "storybook")
        for style in styles:
            for tone in ("light", "dark"):
                with self.subTest(style=style, tone=tone):
                    out = image_gen.build_styled_prompt(
                        "Cross-section of a heart valve",
                        style=style,
                        tone=tone,
                    )
                    self.assertIn("Cross-section of a heart valve", out)
                    if tone == "light":
                        self.assertIn("#fffefa", out)
                    else:
                        self.assertIn("#161b24", out)
                    for phrase in (
                        "NO text",
                        "NO letters",
                        "NO numbers",
                        "NO words",
                        "NO labels",
                        "NO watermarks",
                        "NO legends",
                        "NO arrows with text",
                    ):
                        self.assertIn(phrase, out)

    def test_styles_produce_distinct_prompts(self) -> None:
        prompts = {
            image_gen.build_styled_prompt("Volcano cutaway", style=style, tone="light")
            for style in (
                "editorial_ink",
                "watercolor",
                "cutaway",
                "chalkboard",
                "storybook",
            )
        }
        self.assertEqual(len(prompts), 5)

    def test_unknown_style_and_tone_fall_back_gracefully(self) -> None:
        out = image_gen.build_styled_prompt(
            "Simple pulley",
            style="unknown_style",
            tone="sepia",
        )
        default_out = image_gen.build_styled_prompt(
            "Simple pulley",
            style="editorial_ink",
            tone="light",
        )
        self.assertEqual(out, default_out)


class OfflineAndCacheTests(ImageGenTestBase):
    def test_offline_guard_blocks_network_calls(self) -> None:
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://user--app.modal.run"
        for value in ("1", "true", "YES", "On"):
            with self.subTest(value=value):
                os.environ["HONEYCOMB_CANVAS_OFFLINE"] = value
                with mock.patch.object(image_gen._HTTPS_OPENER, "open") as fake_open:
                    res = image_gen.generate_illustration("Volcano cutaway")
                fake_open.assert_not_called()
                self.assertFalse(res["ok"])
                self.assertTrue(res.get("offline"))
                self.assertEqual(res["error"], "offline")

    def test_memory_and_disk_cache_hits_and_offline_cache_hit(self) -> None:
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://user--app.modal.run"
        with mock.patch.object(
            image_gen._HTTPS_OPENER,
            "open",
            return_value=_FakeHTTPResponse(_ok_payload()),
        ) as fake_open:
            first = image_gen.generate_illustration(
                "  Stratovolcano   cutaway ",
                style="cutaway",
                tone="light",
                aspect="4:3",
            )
            self.assertTrue(first["ok"])
            self.assertFalse(first["cached"])
            self.assertEqual(fake_open.call_count, 1)
            self.assertEqual(
                first["data_url"], f"data:image/webp;base64,{_SAMPLE_B64}"
            )

            # Normalized duplicate prompt hits in-memory LRU without HTTP call.
            second = image_gen.generate_illustration(
                "stratovolcano cutaway",
                style="cutaway",
                tone="light",
                aspect="4:3",
            )
            self.assertTrue(second["ok"])
            self.assertTrue(second["cached"])
            self.assertEqual(fake_open.call_count, 1)

        # Clear in-memory LRU to verify disk cache hit even while offline.
        with image_gen._cache_lock:
            image_gen._memory_cache.clear()
        os.environ["HONEYCOMB_CANVAS_OFFLINE"] = "1"
        with mock.patch.object(image_gen._HTTPS_OPENER, "open") as fake_open:
            third = image_gen.generate_illustration(
                "stratovolcano cutaway",
                style="cutaway",
                tone="light",
                aspect="4:3",
            )
            resolved = image_gen.resolve_cached(
                "Stratovolcano cutaway",
                style="cutaway",
                tone="light",
                aspect="4:3",
            )
        fake_open.assert_not_called()
        self.assertTrue(third["ok"])
        self.assertTrue(third["cached"])
        self.assertIsNotNone(resolved)
        self.assertTrue(resolved["cached"])

    def test_memory_lru_evicts_oldest_beyond_64(self) -> None:
        for i in range(70):
            key = f"k{i:02d}"
            image_gen._memory_put(
                key,
                {
                    "mime": "image/webp",
                    "b64": _SAMPLE_B64,
                    "width": 512,
                    "height": 512,
                    "model": "FLUX.1-schnell",
                },
            )
        with image_gen._cache_lock:
            self.assertEqual(len(image_gen._memory_cache), 64)
            self.assertNotIn("k00", image_gen._memory_cache)
            self.assertNotIn("k05", image_gen._memory_cache)
            self.assertIn("k06", image_gen._memory_cache)
            self.assertIn("k69", image_gen._memory_cache)

    def test_use_cache_false_bypasses_read_and_write(self) -> None:
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://user--app.modal.run"
        with mock.patch.object(
            image_gen._HTTPS_OPENER,
            "open",
            return_value=_FakeHTTPResponse(_ok_payload()),
        ) as fake_open:
            res = image_gen.generate_illustration("Fresh volcano", use_cache=False)
        self.assertTrue(res["ok"])
        self.assertFalse(res["cached"])
        self.assertEqual(fake_open.call_count, 1)
        self.assertIsNone(image_gen.resolve_cached("Fresh volcano"))


class HttpBehaviourTests(ImageGenTestBase):
    def test_token_header_forwarding_and_aspect_dimensions(self) -> None:
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://user--app.modal.run"
        os.environ["HONEYCOMB_IMAGE_TOKEN"] = "secret-test-token"
        captured = {}

        def _fake_open(req, timeout=None):
            captured["url"] = req.full_url
            captured["headers"] = dict(req.header_items())
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _FakeHTTPResponse(_ok_payload(width=768, height=432))

        with mock.patch.object(image_gen._HTTPS_OPENER, "open", side_effect=_fake_open):
            res = image_gen.generate_illustration(
                "Wave interference",
                style="watercolor",
                tone="dark",
                aspect="16:9",
                seed=42,
                timeout_s=19.5,
                use_cache=False,
            )

        self.assertTrue(res["ok"])
        self.assertEqual(res["width"], 768)
        self.assertEqual(res["height"], 432)
        self.assertEqual(captured["timeout"], 19.5)
        self.assertEqual(
            captured["headers"].get("X-honeycomb-token"), "secret-test-token"
        )
        self.assertEqual(captured["body"]["width"], 768)
        self.assertEqual(captured["body"]["height"], 432)
        self.assertEqual(captured["body"]["steps"], 4)
        self.assertEqual(captured["body"]["seed"], 42)
        self.assertIn("#161b24", captured["body"]["prompt"])

    def test_config_file_token_forwarded_when_env_unset(self) -> None:
        self.config_path.write_text(
            json.dumps(
                {
                    "url": "https://user--app.modal.run",
                    "provider": "modal",
                    "token": "cfg-token-123",
                }
            ),
            encoding="utf-8",
        )
        captured = {}

        def _fake_open(req, timeout=None):
            captured["headers"] = dict(req.header_items())
            return _FakeHTTPResponse(_ok_payload())

        with mock.patch.object(image_gen._HTTPS_OPENER, "open", side_effect=_fake_open):
            res = image_gen.generate_illustration("Gear train", use_cache=False)

        self.assertTrue(res["ok"])
        self.assertEqual(captured["headers"].get("X-honeycomb-token"), "cfg-token-123")

    def test_env_endpoint_does_not_leak_config_file_token(self) -> None:
        self.config_path.write_text(
            json.dumps(
                {
                    "url": "https://user--prod.modal.run",
                    "provider": "modal",
                    "token": "prod-secret-token",
                }
            ),
            encoding="utf-8",
        )
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://user--staging.modal.run"
        captured = {}

        def _fake_open(req, timeout=None):
            captured["headers"] = dict(req.header_items())
            return _FakeHTTPResponse(_ok_payload())

        with mock.patch.object(image_gen._HTTPS_OPENER, "open", side_effect=_fake_open):
            res = image_gen.generate_illustration("Staging diagram", use_cache=False)

        self.assertTrue(res["ok"])
        self.assertNotIn("X-honeycomb-token", captured["headers"])

    def test_handles_http_network_timeout_and_malformed_responses(self) -> None:
        os.environ["HONEYCOMB_IMAGE_ENDPOINT"] = "https://user--app.modal.run"
        os.environ["HONEYCOMB_IMAGE_TOKEN"] = "super-secret-xyz"

        cases = [
            (
                "http_502",
                urllib.error.HTTPError(
                    "https://user--app.modal.run", 502, "Bad Gateway", {}, None
                ),
                "http 502",
            ),
            (
                "url_error",
                urllib.error.URLError("dns failure super-secret-xyz"),
                "network error",
            ),
            ("timeout", TimeoutError("timed out"), "timeout"),
            ("bad_json", _FakeHTTPResponse(b"not-json"), "invalid json"),
            (
                "ok_false",
                _FakeHTTPResponse(json.dumps({"ok": False, "error": "boom"}).encode()),
                "boom",
            ),
            (
                "missing_b64",
                _FakeHTTPResponse(
                    json.dumps(
                        {
                            "ok": True,
                            "mime": "image/webp",
                            "width": 640,
                            "height": 480,
                        }
                    ).encode()
                ),
                "malformed",
            ),
            (
                "bad_b64",
                _FakeHTTPResponse(_ok_payload(b64="!!!not-base64!!!")),
                "invalid base64",
            ),
            (
                "bad_mime",
                _FakeHTTPResponse(_ok_payload(mime="text/html")),
                "malformed",
            ),
        ]
        for name, outcome, expected_substr in cases:
            with self.subTest(case=name):
                if isinstance(outcome, Exception):
                    patcher = mock.patch.object(
                        image_gen._HTTPS_OPENER, "open", side_effect=outcome
                    )
                else:
                    patcher = mock.patch.object(
                        image_gen._HTTPS_OPENER, "open", return_value=outcome
                    )
                with patcher:
                    res = image_gen.generate_illustration(
                        f"Case {name}", use_cache=False
                    )
                self.assertFalse(res["ok"])
                self.assertIn(expected_substr, res["error"])
                self.assertNotIn("super-secret-xyz", res["error"])
                self.assertIsInstance(res["elapsed_ms"], float)


if __name__ == "__main__":
    unittest.main()
