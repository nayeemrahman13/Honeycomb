#!/usr/bin/env python3
"""Repeatable macOS-only probe: synthetic native selection -> visible rendered result.

Runs the production /overlay in a standalone, non-activating, alpha-0 WKWebView
(default 1440x900, --width/--height configurable) against the real
server.Handler bound to an ephemeral 127.0.0.1 port, with a deterministic
fixture-backed model client (no live provider/network) and fail-closed stubs
for outgoing calls, warm, image generation and legacy swarm.

For each mode/case it verifies /api/health flags, drives a synthetic lasso,
answers captureRegion with region_ready + fabricated geometry, waits for the
first complete paint, and captures WKWebView-only PNGs with takeSnapshot.
In full mode only, a collapsed pin is opened via the visible button and
recorded in marks_ms. Timings from that case include the extra action.
Quick mode additionally checks the compact card fits the viewport, its caption
and controls are visible inside it, and it does not cover the fabricated
protected source rectangle. Quick osmosis then dispatches real range input
events 10 -> 2 -> 0 -> 10 after first complete paint, recording per state the
visible DOM counts, net direction, visible labels/accessible state, control
visibility and planning requests, with one WK snapshot per state. Clear and a
mid-stream Stop/Clear still verify no stale visible source remains.

All timings are synthetic WKWebView timings (no real capture, OCR, permissions,
provider or network time). Captures go ONLY to a temporary output directory.
"""

from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)
SWIFT_SRC = os.path.join(HERE, "quick_probe.swift")
FIXTURE_DIR = os.path.join(REPO_ROOT, "render-review", "v2-showcase")
ALL_CASES = ["osmosis", "volcano", "globe", "wave"]
BRIEF_CASES = {
    "osmosis": {
        "sources": [{"id": "o1", "text": "Osmosis moves water across a semipermeable membrane toward higher solute concentration.", "x": 0.08, "y": 0.18, "w": 0.62, "h": 0.05}],
        "prompt": "",
        "record": {"say": "Water crosses toward more solute while solute stays put.", "basis": "source", "show": ["osmosis", 2, 10]},
    },
    "volcano": {
        "sources": [{"id": "o1", "text": "The central conduit of a volcano connects the magma chamber to the crater.", "x": 0.08, "y": 0.18, "w": 0.62, "h": 0.05}],
        "prompt": "What is a conduit?",
        "record": {"say": "The conduit carries magma from chamber to crater.", "basis": "source", "show": ["cutaway", "conduit"]},
    },
    "globe": {
        "sources": [{"id": "o1", "text": "In an aside, an actor speaks a secret plan directly to the groundlings while the other character cannot hear it.", "x": 0.08, "y": 0.18, "w": 0.62, "h": 0.05}],
        "prompt": "Who hears the aside?",
        "record": {"say": "The audience hears the aside; the other character does not.", "basis": "source", "show": [
            "contrast",
            ["Audience (groundlings)", "Hears the secret plan spoken straight to them."],
            ["Other character", "Cannot hear the aside on stage."],
            "speaks a secret plan directly to the groundlings",
        ]},
    },
    "wave": {
        "sources": [{"id": "o1", "text": "Two equal sine waves travel together, half a period apart.", "x": 0.08, "y": 0.18, "w": 0.62, "h": 0.05}],
        "prompt": "What happens to their sum?",
        "record": {"say": "Half a turn apart, equal waves cancel everywhere.", "basis": "source", "show": ["waves", 1, 1, 0.5]},
    },
    "grouping": {
        "sources": [{"id": "o1", "text": "Eight query heads share two key/value heads evenly.", "x": 0.08, "y": 0.18, "w": 0.62, "h": 0.05}],
        "prompt": "How many query heads per KV head?",
        "record": {"say": "Each KV head serves four of the eight query heads.", "basis": "source", "show": ["split", 8, "query heads", 2, "KV heads"]},
    },
}
CROP_RECT = {"x": 0.05, "y": 0.15, "w": 0.7, "h": 0.2}
RANGE_STATES = [
    {"value": 10, "label": "s10"},
    {"value": 2, "label": "s2"},
    {"value": 0, "label": "s0"},
    {"value": 10, "label": "s10_again"},
]
ENV_KEYS = (
    "HONEYCOMB_QUICK_EXPLAIN",
    "HONEYCOMB_QUICK_WRITER",
    "HONEYCOMB_QUICK_BRIEF",
    "HONEYCOMB_CANVAS_V2",
    "HONEYCOMB_CANVAS_OFFLINE",
    "HONEYCOMB_CANVAS",
    "HONEYCOMB_SIMPLE_DOCK",
    "HONEYCOMB_WARM_CONNECTION",
    "HONEYCOMB_EXTENSION_IDS",
)


def png_info(path):
    """Read PNG dimensions/bytes/hash with stdlib only."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(24)
            fh.seek(0)
            body = fh.read()
        if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
            return {"ok": False, "error": "not a PNG signature"}
        width, height = struct.unpack(">II", head[16:24])
        return {
            "ok": True, "width_px": width, "height_px": height,
            "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest(),
        }
    except OSError as exc:
        return {"ok": False, "error": str(exc)}


def load_fixture(case):
    path = os.path.join(FIXTURE_DIR, "live_%s.json" % case)
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not data.get("ok"):
        raise RuntimeError("fixture %s is not ok" % path)
    lesson = data.get("input")
    if not isinstance(lesson, dict) or not isinstance(lesson.get("beats"), list) or not lesson["beats"]:
        raise RuntimeError("fixture %s has no input lesson beats" % path)
    if not isinstance(data.get("sources"), list) or not data["sources"]:
        raise RuntimeError("fixture %s has no sources" % path)
    return data


def fixture_ndjson_lines(fixture):
    lesson = fixture["input"]
    header = {}
    for key in ("subject", "depth", "anchor", "expandable"):
        if key in lesson and lesson[key] is not None:
            header[key] = lesson[key]
    lines = [json.dumps(header, ensure_ascii=False, sort_keys=True)]
    for beat in lesson.get("beats") or []:
        lines.append(json.dumps(beat, ensure_ascii=False, sort_keys=True))
    for claim in lesson.get("claims") or []:
        lines.append(json.dumps(claim, ensure_ascii=False, sort_keys=True))
    return lines


class FixtureClient:
    """Deterministic model client: streams fixture NDJSON, slow on call #2."""

    def __init__(self, lines, slow_call_index=2, slow_delay_s=0.25):
        self.lines = list(lines)
        self.text = "\n".join(self.lines) + "\n"
        self.slow_call_index = slow_call_index
        self.slow_delay_s = slow_delay_s
        self.calls = []
        self.last_usage = {
            "prompt_tokens": 64, "completion_tokens": 128,
            "total_tokens": 192, "model": "deterministic-fixture",
        }

    def stream_json(self, messages, on_delta):
        index = len(self.calls) + 1
        info = {
            "call_index": index,
            "slow": index == self.slow_call_index,
            "completed": False,
            "aborted": False,
            "abort_error": None,
        }
        self.calls.append(info)
        try:
            for line in self.lines:
                if info["slow"]:
                    time.sleep(self.slow_delay_s)
                payload = line + "\n"
                for i in range(0, len(payload), 37):
                    on_delta(payload[i:i + 37])
            info["completed"] = True
        except BaseException as exc:  # noqa: BLE001 - includes _ClientGone / _QuickStreamStop
            info["abort_error"] = type(exc).__name__
            if type(exc).__name__ == "_QuickStreamStop":
                info["completed"] = True
            else:
                info["aborted"] = True
            raise
        return self.text


class FailClosedSwarm:
    """Object just real enough for the v2 route; every legacy method blocks."""

    class _Store:
        def get(self, sid):
            return None

        def put(self, **kw):
            raise AssertionError("fail-closed: swarm snapshot store put blocked")

    def __init__(self, blocked):
        self._blocked = blocked
        self._store = self._Store()

    def get_snapshot_store(self):
        return self._store

    def __getattr__(self, name):
        def _blocked(*args, **kwargs):
            self._blocked.append("swarm.%s" % name)
            raise AssertionError("fail-closed: swarm.%s blocked" % name)

        return _blocked


class ServerHarness:
    """Real server.Handler on ephemeral 127.0.0.1 with fail-closed stubs."""

    def __init__(self):
        self.blocked = []
        self.region_posts = []
        self.orig = {}
        self.httpd = None
        self.thread = None
        self.port = None

    def install_patches(self):
        import image_gen
        import server

        self.orig = {
            "get_swarm": server._get_swarm,
            "get_nexus": server._get_nexus,
            "load_key": server._load_key,
            "warm": server._warm_lesson_connection,
            "img_is_configured": image_gen.is_configured,
            "img_generate": image_gen.generate_illustration,
            "h_swarm_region": server.Handler._h_swarm_region,
            "h_lesson_warm": server.Handler._h_lesson_warm,
            "h_lesson_illustration": server.Handler._h_lesson_illustration,
            "client_override": server._CANVAS_CLIENT_OVERRIDE,
        }
        blocked = self.blocked
        swarm = FailClosedSwarm(blocked)

        def _block_nexus(*args, **kwargs):
            blocked.append("_get_nexus")
            raise AssertionError("fail-closed: live Nexus/outgoing call blocked")

        def _block_key(*args, **kwargs):
            blocked.append("_load_key")
            raise AssertionError("fail-closed: provider key load blocked")

        def _block_warm(*args, **kwargs):
            blocked.append("warm")
            return "blocked"

        def _block_generate(*args, **kwargs):
            blocked.append("image_gen.generate_illustration")
            raise AssertionError("fail-closed: image generation blocked")

        server._get_swarm = lambda: swarm
        server._get_nexus = _block_nexus
        server._load_key = _block_key
        server._warm_lesson_connection = _block_warm
        image_gen.is_configured = lambda: False
        image_gen.generate_illustration = _block_generate

        harness = self

        def _record_region(handler_self, payload):
            snapshot = json.loads(json.dumps(payload)) if isinstance(payload, dict) else payload
            harness.region_posts.append(snapshot)
            return harness.orig["h_swarm_region"](handler_self, payload)

        def _record_warm(handler_self, payload):
            blocked.append("endpoint:/api/lesson/warm")
            return harness.orig["h_lesson_warm"](handler_self, payload)

        def _record_illustration(handler_self, payload):
            blocked.append("endpoint:/api/lesson/illustration")
            return harness.orig["h_lesson_illustration"](handler_self, payload)

        server.Handler._h_swarm_region = _record_region
        server.Handler._h_lesson_warm = _record_warm
        server.Handler._h_lesson_illustration = _record_illustration

    def restore_patches(self):
        import image_gen
        import server

        if not self.orig:
            return
        server._get_swarm = self.orig["get_swarm"]
        server._get_nexus = self.orig["get_nexus"]
        server._load_key = self.orig["load_key"]
        server._warm_lesson_connection = self.orig["warm"]
        image_gen.is_configured = self.orig["img_is_configured"]
        image_gen.generate_illustration = self.orig["img_generate"]
        server.Handler._h_swarm_region = self.orig["h_swarm_region"]
        server.Handler._h_lesson_warm = self.orig["h_lesson_warm"]
        server.Handler._h_lesson_illustration = self.orig["h_lesson_illustration"]
        server._CANVAS_CLIENT_OVERRIDE = self.orig["client_override"]

    def start(self, client):
        import server

        server._CANVAS_CLIENT_OVERRIDE = client
        try:
            server._CANVAS_SESSIONS.clear()
            server._CANVAS_REQUESTS.clear()
        except Exception:
            pass
        self.httpd = server.HoneycombServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.httpd.allowed_port = self.port
        self.httpd.handle_error = lambda request, client_address: None
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.httpd is not None:
            try:
                self.httpd.shutdown()
            except Exception:
                pass
            try:
                self.httpd.server_close()
            except Exception:
                pass
        if self.thread is not None:
            self.thread.join(timeout=2)
        self.httpd = None
        self.thread = None

    def get_health(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request("GET", "/api/health", headers={"Host": "127.0.0.1:%d" % self.port})
            resp = conn.getresponse()
            return resp.status, json.loads(resp.read().decode("utf-8"))
        finally:
            conn.close()


def set_mode_env(mode, writer="direct"):
    for key in ENV_KEYS:
        os.environ.pop(key, None)
    os.environ["HONEYCOMB_CANVAS_V2"] = "1"
    if mode == "quick":
        os.environ["HONEYCOMB_QUICK_EXPLAIN"] = "1"
        if writer == "brief":
            os.environ["HONEYCOMB_QUICK_WRITER"] = "brief"


def compile_swift(tmp_dir):
    if sys.platform != "darwin":
        raise RuntimeError("macOS-only harness: platform is %s" % sys.platform)
    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise RuntimeError("swiftc not found on PATH (install Xcode Command Line Tools)")
    binary = os.path.join(tmp_dir, "quick_probe_bin")
    cmd = [
        swiftc, "-O", "-swift-version", "5", SWIFT_SRC, "-o", binary,
        "-framework", "AppKit", "-framework", "WebKit",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError("swiftc failed (%d):\n%s\n%s" % (
            proc.returncode, proc.stdout[-2000:], proc.stderr[-2000:]))
    return binary


# --------------------------------------------------------------------------
# Geometry / value helpers
# --------------------------------------------------------------------------

def _num(value):
    if isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def rect_ok(rect):
    return (
        isinstance(rect, dict)
        and all(_num(rect.get(k)) is not None for k in ("x", "y", "w", "h"))
        and _num(rect.get("w")) > 1 and _num(rect.get("h")) > 1
    )


def rect_inside(inner, outer, tol=1.0):
    if not (rect_ok(inner) and rect_ok(outer)):
        return False
    return (
        inner["x"] >= outer["x"] - tol and inner["y"] >= outer["y"] - tol
        and inner["x"] + inner["w"] <= outer["x"] + outer["w"] + tol
        and inner["y"] + inner["h"] <= outer["y"] + outer["h"] + tol
    )


def rects_overlap(a, b, tol=0.5):
    if not (rect_ok(a) and rect_ok(b)):
        return False
    return (
        a["x"] < b["x"] + b["w"] - tol and a["x"] + a["w"] > b["x"] + tol
        and a["y"] < b["y"] + b["h"] - tol and a["y"] + a["h"] > b["y"] + tol
    )


def norm_to_px(norm, vw, vh):
    return {
        "x": _num(norm.get("x")) * vw, "y": _num(norm.get("y")) * vh,
        "w": _num(norm.get("w")) * vw, "h": _num(norm.get("h")) * vh,
    }


def fixture_left_solute(fixture):
    """Independent expected left-side solute count from the fixture's drawing."""
    for beat in fixture["input"].get("beats") or []:
        for elem in beat.get("elements") or []:
            if isinstance(elem, dict) and elem.get("t") == "particles":
                for sp in elem.get("species") or []:
                    if isinstance(sp, dict) and sp.get("crosses") is False:
                        counts = sp.get("counts")
                        if isinstance(counts, list) and counts:
                            val = _num(counts[0])
                            if val is not None:
                                return int(round(val))
    return 2


def check_capture(name, cap, capture_dir, failures, label=None):
    tag = label or ("capture %s" % name)
    if not isinstance(cap, dict) or cap.get("ok") is not True:
        failures.append("%s failed: %r" % (tag, cap))
        return None
    path = cap.get("path")
    if not path or not os.path.isfile(path):
        failures.append("%s file missing: %r" % (tag, path))
        return None
    if not os.path.abspath(path).startswith(os.path.abspath(capture_dir) + os.sep):
        failures.append("%s not inside temporary output dir: %r" % (tag, path))
        return None
    info = png_info(path)
    if not info.get("ok"):
        failures.append("%s not a valid PNG: %r" % (tag, info))
        return None
    if info.get("width_px") != cap.get("width_px") or info.get("height_px") != cap.get("height_px"):
        failures.append("%s PNG dims mismatch: %r vs %r" % (tag, info, cap))
    return info.get("sha256")


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------

def validate_card_fit(mode, rendered, fixture, failures, tag="rendered card", crop_used=None):
    """Quick compact card: fits viewport, caption visible, controls inside, clear of source."""
    if mode != "quick":
        return
    vp = rendered.get("viewport") or {}
    vw, vh = _num(vp.get("w")), _num(vp.get("h"))
    card = rendered.get("card") or {}
    if not (vw and vh and rect_ok(card)):
        failures.append("%s bounds invalid" % tag)
        return
    viewport_rect = {"x": 0, "y": 0, "w": vw, "h": vh}
    if not rect_inside(card, viewport_rect, tol=0.5):
        failures.append("%s outside viewport: %r in %sx%s" % (tag, card, vw, vh))

    cap = rendered.get("caption") or {}
    if not (cap.get("visible") is True and str(cap.get("text") or "").strip()):
        failures.append("%s: quick caption missing or hidden: %r" % (tag, cap))
    elif not rect_inside(cap.get("rect"), card):
        failures.append("%s: quick caption outside card bounds: %r" % (tag, cap.get("rect")))

    controls = rendered.get("controls") or []
    if not controls:
        failures.append("%s: no visible controls" % tag)
    for c in controls:
        if not rect_inside(c.get("rect"), card):
            failures.append("%s: control %r outside card bounds: %r" % (tag, c.get("cls"), c.get("rect")))
        if not rect_inside(c.get("rect"), viewport_rect, tol=0.5):
            failures.append("%s: control %r outside viewport" % (tag, c.get("cls")))

    for src in fixture.get("sources") or []:
        if all(_num(src.get(k)) is not None for k in ("x", "y", "w", "h")):
            src_rect = norm_to_px(src, vw, vh)
            if rects_overlap(card, src_rect):
                failures.append("%s overlaps protected source rectangle %r: card=%r source=%r" % (
                    tag, src.get("id"), card, src_rect))
    crop = crop_used or CROP_RECT
    if all(_num(crop.get(k)) is not None for k in ("x", "y", "w", "h")):
        crop_rect = norm_to_px(crop, vw, vh)
        if rects_overlap(card, crop_rect):
            failures.append("%s overlaps fabricated selection crop: card=%r crop=%r" % (tag, card, crop_rect))


def _parse_readout(text):
    if "=" not in text:
        return text.strip().lower(), None
    lab, val = text.rsplit("=", 1)
    return lab.strip().lower(), _num(val.strip())


def _count_in(particles, kind, comp):
    """Count marks in a compartment; an empty compartment has zero marks."""
    d = (particles or {}).get(kind)
    if not isinstance(d, dict):
        return None
    val = d.get(comp, 0)
    return int(val) if isinstance(val, (int, float)) else None


def validate_range_states(run, res, fixture, failures):
    """Quick osmosis: real range events 10 -> 2 -> 0 -> 10, verified from visible DOM."""
    states = res.get("range_states") or []
    if len(states) != len(RANGE_STATES):
        failures.append("quick osmosis expected %d range states, saw %d" % (len(RANGE_STATES), len(states)))
        return
    left_solute = fixture_left_solute(fixture)
    expected = [
        (10, "right", "→"),
        (2, "balanced", "⇄"),
        (0, "left", "←"),
        (10, "right", "→"),
    ]
    expected_caption = " ".join(str(fixture["input"]["beats"][0].get("caption") or "").split())
    captures = res.get("captures") or {}
    records = []
    hashes = {}
    for st, spec, (s_val, direction, glyph) in zip(states, RANGE_STATES, expected):
        label = spec["label"]
        tag = "range state %s (S=%s)" % (label, s_val)
        if st.get("label") != label:
            failures.append("%s: label mismatch %r" % (tag, st.get("label")))
        if _num(st.get("target")) != s_val:
            failures.append("%s: target mismatch %r" % (tag, st.get("target")))
        if bool(st.get("dispatched")) != (label != "s10"):
            failures.append("%s: dispatched flag %r" % (tag, st.get("dispatched")))
        m = st.get("metrics") or {}
        vp = m.get("viewport") or {}
        vw, vh = _num(vp.get("w")), _num(vp.get("h"))
        card = m.get("card") or {}
        viewport_rect = {"x": 0, "y": 0, "w": vw or 0, "h": vh or 0}
        if not (vw and vh and rect_ok(card)):
            failures.append("%s: card bounds invalid: %r" % (tag, card))
        else:
            if not rect_inside(card, viewport_rect, tol=0.5):
                failures.append("%s: card outside viewport: %r" % (tag, card))
        if m.get("quick_view") is not True:
            failures.append("%s: card is not data-quick" % tag)
        if m.get("compact") is True:
            failures.append("%s: card collapsed to compact pin (placement=%r)" % (tag, m.get("placement")))

        cap = m.get("caption") or {}
        if not (cap.get("visible") is True and str(cap.get("text") or "").strip()):
            failures.append("%s: caption missing or hidden: %r" % (tag, cap))
        else:
            cap_text = " ".join(str(cap.get("text")).split())
            if expected_caption and cap_text != expected_caption:
                failures.append("%s: caption changed: %r" % (tag, cap_text))
            if rect_ok(card) and not rect_inside(cap.get("rect"), card):
                failures.append("%s: caption outside card bounds" % tag)

        controls = m.get("controls") or []
        ranges = [c for c in controls if c.get("tag") == "input" and str(c.get("type") or "").lower() == "range"]
        if len(ranges) != 1:
            failures.append("%s: expected exactly one visible range control, saw %d" % (tag, len(ranges)))
        else:
            rng = ranges[0]
            rval = _num(rng.get("value"))
            if rval is None or abs(rval - s_val) > 1e-6:
                failures.append("%s: range value %r != %s" % (tag, rng.get("value"), s_val))
            if rng.get("disabled"):
                failures.append("%s: range control disabled" % tag)
            if not str(rng.get("label") or "").strip():
                failures.append("%s: range control has no accessible label" % tag)
            rmin, rmax = _num(rng.get("min")), _num(rng.get("max"))
            if rmin is None or rmax is None or not (rmin <= s_val <= rmax):
                failures.append("%s: range bounds invalid: min=%r max=%r" % (tag, rng.get("min"), rng.get("max")))
            if rect_ok(card) and not rect_inside(rng.get("rect"), card):
                failures.append("%s: range control outside card bounds: %r" % (tag, rng.get("rect")))
            if not rect_inside(rng.get("rect"), viewport_rect, tol=0.5):
                failures.append("%s: range control outside viewport" % tag)
        close_visible = any(
            c.get("tag") == "button" and "hc-lesson-close" in str(c.get("cls") or "")
            for c in controls
        )
        if not close_visible:
            failures.append("%s: visible close/dismiss control missing" % tag)
        for c in controls:
            is_range = c.get("tag") == "input" and str(c.get("type") or "").lower() == "range"
            is_close = c.get("tag") == "button" and "hc-lesson-close" in str(c.get("cls") or "")
            if not (is_range or is_close):
                failures.append("%s: unexpected visible control %s.%s" % (tag, c.get("tag"), c.get("cls")))
            if rect_ok(card) and not rect_inside(c.get("rect"), card):
                failures.append("%s: control %s.%s outside card bounds" % (tag, c.get("tag"), c.get("cls")))

        prompt = m.get("prompt") or {}
        if not (prompt.get("visible") is True and str(prompt.get("text") or "").strip()):
            failures.append("%s: interaction prompt missing or hidden: %r" % (tag, prompt))
        elif rect_ok(card) and not rect_inside(prompt.get("rect"), card):
            failures.append("%s: interaction prompt outside card bounds" % tag)

        readouts = m.get("readouts") or []
        vis_readouts = [r for r in readouts if r.get("visible") is True]
        if not vis_readouts:
            failures.append("%s: no visible readouts: %r" % (tag, readouts))
        parsed = []
        for r in vis_readouts:
            rtext = str(r.get("text") or "").strip()
            if rect_ok(card) and not rect_inside(r.get("rect"), card):
                failures.append("%s: readout outside card bounds: %r" % (tag, rtext))
            lab, val = _parse_readout(rtext)
            if re.search(r"\b(flow|flux|rate|speed)\b", lab, re.I):
                failures.append("%s: rate-style readout reported: %r" % (tag, rtext))
            parsed.append((lab, val, rtext))
        right_vals = [v for lab, v, _t in parsed if "solute on right" in lab]
        if not right_vals:
            failures.append("%s: missing 'solute on right' readout: %r" % (tag, [t for _l, _v, t in parsed]))
        elif any(v is None or abs(v - s_val) > 1e-6 for v in right_vals):
            failures.append("%s: 'solute on right' readout does not equal %s: %r" % (tag, s_val, [t for _l, _v, t in parsed]))
        for lab, val, rtext in parsed:
            if "solute on left" in lab and (val is None or abs(val - left_solute) > 1e-6):
                failures.append("%s: 'solute on left' readout != %s: %r" % (tag, left_solute, rtext))
            if "difference" in lab and (val is None or abs(val - (s_val - left_solute)) > 1e-6):
                failures.append("%s: difference readout != %s: %r" % (tag, s_val - left_solute, rtext))

        particles = m.get("particles") or {}
        left_n = _count_in(particles, "blocked", "left")
        right_n = _count_in(particles, "blocked", "right")
        if left_n is None or right_n is None:
            failures.append("%s: solute (blocked) particle marks missing: %r" % (tag, particles))
        else:
            if left_n != left_solute:
                failures.append("%s: left solute marks=%d expected %d" % (tag, left_n, left_solute))
            if right_n != s_val:
                failures.append("%s: right solute marks=%d expected %d" % (tag, right_n, s_val))
        water_left = _count_in(particles, "crossing", "left")
        water_right = _count_in(particles, "crossing", "right")
        if not water_left or not water_right:
            failures.append("%s: water (crossing) marks missing on a side: %r" % (tag, particles))

        flux = m.get("flux") or {}
        flux_text = str(flux.get("text") or "").strip()
        if not flux:
            failures.append("%s: no visible net-direction badge" % tag)
        else:
            if flux.get("visible") is not True:
                failures.append("%s: net-direction badge hidden" % tag)
            if glyph not in flux_text:
                failures.append("%s: visible net label %r missing %r" % (tag, flux_text, glyph))
            if re.search(r"\d", flux_text):
                failures.append("%s: visible net label reports a number: %r" % (tag, flux_text))
            if flux.get("dir") is not None and flux.get("dir") != direction:
                failures.append("%s: net direction %r != %s (label %r)" % (tag, flux.get("dir"), direction, flux_text))

        side_labels = m.get("side_labels") or {}
        ll = str(side_labels.get("left") or "").strip()
        rl = str(side_labels.get("right") or "").strip()
        if not ll or not rl:
            failures.append("%s: side labels missing: %r" % (tag, side_labels))
        else:
            for side, lab, own, other in (
                ("left", ll, left_n, right_n), ("right", rl, right_n, left_n)
            ):
                if re.search(r"\blow\b", lab, re.I) and not (own is not None and other is not None and own < other):
                    failures.append("%s: stale 'low' label on %s (%r) with counts %r/%r" % (
                        tag, side, lab, left_n, right_n))
                if re.search(r"\bhigh\b", lab, re.I) and not (own is not None and other is not None and own > other):
                    failures.append("%s: stale 'high' label on %s (%r) with counts %r/%r" % (
                        tag, side, lab, left_n, right_n))

        svgs = m.get("svgs") or []
        vis_svgs = [s for s in svgs if s.get("visible") is True]
        if not vis_svgs:
            failures.append("%s: rendered SVG not visible inside card" % tag)
        else:
            if not any(str(s.get("aria_label") or s.get("title") or "").strip() for s in vis_svgs):
                failures.append("%s: rendered SVG has no accessible name" % tag)
        if not str(m.get("card_aria_label") or "").strip():
            failures.append("%s: card has no accessible label" % tag)

        planning = m.get("planning") or {}
        if planning.get("region_fetches") != 1:
            failures.append("%s: planning region fetches=%r expected 1 (zero extra planning)" % (
                tag, planning.get("region_fetches")))
        if planning.get("swarm_fetches") != 0:
            failures.append("%s: planning swarm fetches=%r expected 0" % (tag, planning.get("swarm_fetches")))
        if planning.get("blocked"):
            failures.append("%s: blocked requests during range move: %r" % (tag, planning.get("blocked")))

        snap = st.get("snapshot") or {}
        if not isinstance(captures.get("range_" + label), dict):
            failures.append("%s: snapshot missing from captures" % tag)
        sha = check_capture("range_" + label, snap, run["capture_dir"], failures, label="%s snapshot" % tag)
        if sha:
            hashes[label] = sha

        records.append({
            "counts": (left_n, right_n),
            "water": (water_left, water_right),
            "flux": (flux.get("dir"), flux_text),
            "labels": (ll, rl),
            "readouts": [r.get("text") for r in vis_readouts],
            "caption": cap.get("text"),
            "accessible": (
                [(s.get("role"), s.get("aria_label"), s.get("title")) for s in vis_svgs],
                m.get("card_aria_label"),
                next((c.get("label") for c in ranges), None),
            ),
        })

    if len(records) == len(expected):
        if records[0] != records[3]:
            diff = [k for k in records[0] if records[0][k] != records[3][k]]
            failures.append("range return 10->...->10 did not restore original state: %r" % diff)
        for a, b in ((0, 1), (1, 2)):
            if records[a] == records[b]:
                failures.append("range state %s and %s are identical; range move had no visible effect" % (
                    RANGE_STATES[a]["label"], RANGE_STATES[b]["label"]))
    distinct = ["s10", "s2", "s0"]
    for i, a in enumerate(distinct):
        for b in distinct[i + 1:]:
            if a in hashes and b in hashes and hashes[a] == hashes[b]:
                failures.append("range snapshots %s and %s are byte-identical" % (a, b))


def validate_run(run):
    failures = []
    res = run["probe"]
    if not isinstance(res, dict):
        return ["probe result missing"]
    if res.get("ok") is not True:
        failures.append("probe failed: %s" % res.get("error"))

    health = run.get("health") or {}
    if health.get("canvas_v2") is not True:
        failures.append("health did not advertise canvas_v2")
    if run["mode"] == "quick":
        if health.get("quick_explain") is not True:
            failures.append("quick mode health did not advertise quick_explain")
        if run.get("writer") == "brief":
            if health.get("quick_writer") != "brief":
                failures.append("brief writer health did not advertise quick_writer=brief")
        elif "quick_writer" in health:
            failures.append("direct quick mode health unexpectedly advertised quick_writer=%r" % health.get("quick_writer"))
    elif health.get("quick_explain") is True or "quick_explain" in health:
        failures.append("default opt-out health unexpectedly advertised quick_explain")

    posts = run.get("region_posts") or []
    if not posts:
        failures.append("no /api/explain-region request was observed")
    for idx, post in enumerate(posts):
        if not isinstance(post, dict):
            failures.append("region post %d not an object" % idx)
            continue
        if post.get("canvas_v") != 2:
            failures.append("region post %d canvas_v=%r" % (idx, post.get("canvas_v")))
        if run["mode"] == "quick":
            if post.get("quick_explain") is not True:
                failures.append("quick mode region post %d quick_explain=%r" % (idx, post.get("quick_explain")))
            if run.get("writer") == "brief" and post.get("quick_writer") != "brief":
                failures.append("brief mode region post %d quick_writer=%r" % (idx, post.get("quick_writer")))
            if run.get("writer") != "brief" and post.get("quick_writer") == "brief":
                failures.append("direct mode region post %d unexpectedly sent quick_writer=brief" % idx)
        elif post.get("quick_explain") is True:
            failures.append("default opt-out region post %d sent quick_explain=true" % idx)
    if len(posts) < 2:
        failures.append("expected 2 /api/explain-region requests (render + midstream), saw %d" % len(posts))
    is_quick_osmosis = run["mode"] == "quick" and run["case"] == "osmosis"
    if is_quick_osmosis and len(posts) != 2:
        failures.append("quick osmosis range moves triggered extra planning: saw %d region posts" % len(posts))

    if run.get("blocked"):
        failures.append("fail-closed seams were hit: %r" % (run.get("blocked"),))

    calls = run.get("client_calls") or []
    if len(calls) < 2:
        failures.append("expected 2 deterministic client calls, saw %d" % len(calls))
    else:
        if not calls[0].get("completed"):
            failures.append("first deterministic client call did not complete")
        if not calls[1].get("slow"):
            failures.append("second deterministic client call was not the slow stop-test call")
    if is_quick_osmosis and len(calls) != 2:
        failures.append("quick osmosis range moves triggered extra model planning: saw %d client calls" % len(calls))

    if res.get("ok") is not True:
        return failures

    window = res.get("window") or {}
    if window.get("app_became_active") is True:
        failures.append("probe app became active (would alter focus)")
    if window.get("frontmost_was_self_before") is True or window.get("frontmost_was_self_after") is True:
        failures.append("probe process became the frontmost application")
    if res.get("blocked_capture_screen"):
        failures.append("overlay attempted a blocked full-screen capture")

    rendered = res.get("rendered") or {}
    if int(rendered.get("svg_count") or 0) < 1:
        failures.append("no rendered SVG observed in lesson card")
    bounds = rendered.get("svg_bounds") or {}
    if not (float(bounds.get("w") or 0) > 1 and float(bounds.get("h") or 0) > 1):
        failures.append("rendered SVG bounds invalid: %r" % (bounds,))
    card = rendered.get("card") or {}
    if not (float(card.get("w") or 0) > 1 and float(card.get("h") or 0) > 1):
        failures.append("rendered card bounds invalid: %r" % (card,))
    if not rendered.get("controls"):
        failures.append("no visible controls observed in rendered card")
    if rendered.get("compact") is True:
        failures.append("rendered card collapsed to compact pin instead of showing its SVG")
    if run["mode"] == "quick":
        if rendered.get("quick_view") is not True:
            failures.append("quick mode did not render with data-quick=true (isQuickExplain handshake)")
    elif rendered.get("quick_view") is True:
        failures.append("default opt-out unexpectedly rendered with data-quick=true")
    if not rendered.get("subject") and not (rendered.get("captions") or []):
        failures.append("rendered lesson has neither subject nor caption")

    validate_card_fit(run["mode"], rendered, run.get("fixture_data") or {}, failures,
                      crop_used=res.get("crop_rect"))

    timing = rendered.get("timing") or {}
    flags = timing.get("flags") or {}
    if timing.get("closed") is not True or flags.get("final") is not True:
        failures.append("lesson timing did not reach closed+final: %r" % (timing,))
    if flags.get("failed") is True or flags.get("aborted") is True:
        failures.append("lesson timing flags failed/aborted: %r" % (flags,))

    expected_beats = 1 if run["mode"] == "quick" else run["expected_beats"]
    if int(rendered.get("beats") or 0) != expected_beats:
        failures.append("rendered beats=%r expected %r" % (rendered.get("beats"), expected_beats))

    if is_quick_osmosis:
        validate_range_states(run, res, run.get("fixture_data") or {}, failures)

    cleared = res.get("cleared") or {}
    if cleared.get("stale_visible_source") is not False:
        failures.append("Clear left stale visible source: %r" % (cleared.get("stale_visible_source"),))
    stopped = res.get("stopped") or {}
    if stopped.get("stale_visible_source") is not False:
        failures.append("mid-stream Stop/Clear left stale visible source")
    if int(res.get("stop_max_visible_cards_during_wait") or 0) != 0:
        failures.append("a lesson card appeared after mid-stream Stop/Clear")
    if int(res.get("stop_max_visible_svgs_during_wait") or 0) != 0:
        failures.append("an SVG appeared after mid-stream Stop/Clear")

    deltas = res.get("deltas_ms") or {}
    for key in (
        "selection_to_capture_request_ms",
        "capture_request_to_region_ready_ms",
        "region_ready_to_final_dom_ms",
        "region_ready_to_snapshot_done_ms",
        "selection_to_snapshot_done_ms",
        "stop_clear_sent_to_stop_verified_ms",
    ):
        val = deltas.get(key)
        if not isinstance(val, (int, float)) or val < 0:
            failures.append("missing/negative synthetic timing %s=%r" % (key, val))

    captures = res.get("captures") or {}
    for name in ("rendered", "cleared", "stopped"):
        check_capture(name, captures.get(name), run["capture_dir"], failures)

    final_probe_log = (stopped.get("probe") or cleared.get("probe") or rendered.get("probe") or {})
    for item in final_probe_log.get("blocked") or []:
        failures.append("page fetch guard blocked request: %r" % (item,))
    aborted_paths = [str(a.get("path") or "") for a in (final_probe_log.get("aborted") or [])]
    if "/api/explain-region" not in aborted_paths:
        failures.append("overlay did not abort the mid-stream /api/explain-region fetch on Stop/Clear")
    stop_flags = ((stopped.get("timing") or {}).get("flags") or {})
    if stop_flags.get("aborted") is not True:
        failures.append("mid-stream Stop/Clear did not mark the in-flight lesson timing as aborted")
    for item in final_probe_log.get("fetches") or []:
        url = str(item.get("url") or "")
        if url.startswith("http://") and not url.startswith("http://127.0.0.1:%d/" % run["port"]):
            failures.append("page fetched non-loopback URL: %r" % (url,))
    return failures


# --------------------------------------------------------------------------
# Runner
# --------------------------------------------------------------------------

def run_case(binary, mode, case, capture_dir, args):
    import server  # noqa: F401 - imported to confirm module loads

    writer = getattr(args, "writer", "direct")
    if mode == "quick" and writer == "brief":
        spec = BRIEF_CASES[case]
        fixture = {
            "ok": True,
            "sources": spec["sources"],
            "prompt": spec["prompt"],
            "input": {"beats": [{"caption": spec["record"]["say"]}]},
        }
        lines = [json.dumps(spec["record"], ensure_ascii=False)]
    else:
        fixture = load_fixture(case)
        lines = fixture_ndjson_lines(fixture)
    client = FixtureClient(lines, slow_call_index=2, slow_delay_s=args.slow_delay)
    harness = ServerHarness()
    harness.install_patches()
    run = {
        "mode": mode,
        "writer": writer,
        "case": case,
        "capture_dir": capture_dir,
        "expected_beats": len(fixture["input"].get("beats") or []),
        "fixture_data": fixture,
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
    }
    try:
        set_mode_env(mode, writer=writer)
        harness.start(client)
        run["port"] = harness.port
        status, health = harness.get_health()
        run["health_status"] = status
        run["health"] = health

        prefix = "%s_%s" % (mode, case)
        config = {
            "url": "http://127.0.0.1:%d/overlay" % harness.port,
            "width": args.width,
            "height": args.height,
            "outDir": capture_dir,
            "prefix": prefix,
            "quick": mode == "quick",
            "resultPath": os.path.join(capture_dir, prefix + "_result.json"),
            "timeoutS": args.case_timeout,
            "stopAfterRegionMs": args.stop_after_ms,
            "stopWaitMs": args.stop_wait_ms,
            "sourceBlocks": fixture["sources"],
            "cropRect": CROP_RECT,
            "prompt": fixture.get("prompt") or "",
            "cropB64": "ZmFrZQ==",
            "rangeStates": RANGE_STATES if (mode == "quick" and case == "osmosis") else [],
        }
        cfg_path = os.path.join(capture_dir, prefix + "_config.json")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            json.dump(config, fh, indent=2, sort_keys=True)

        try:
            proc = subprocess.run(
                [binary, cfg_path], capture_output=True, text=True, timeout=args.case_timeout + 15
            )
            run["swift_exit"] = proc.returncode
            if proc.returncode != 0:
                run["swift_stderr"] = proc.stderr[-2000:]
        except subprocess.TimeoutExpired:
            run["swift_exit"] = "timeout"
        probe_result = None
        result_path = config["resultPath"]
        if os.path.isfile(result_path):
            try:
                with open(result_path, "r", encoding="utf-8") as fh:
                    probe_result = json.load(fh)
            except Exception as exc:
                run["result_parse_error"] = str(exc)
        if probe_result is None:
            probe_result = {"ok": False, "error": "probe result file missing (swift_exit=%r)" % run.get("swift_exit")}
        run["probe"] = probe_result
        run["region_posts"] = list(harness.region_posts)
        run["client_calls"] = list(client.calls)
        run["blocked"] = list(harness.blocked)
    except Exception as exc:
        run["probe"] = {"ok": False, "error": "%s: %s" % (type(exc).__name__, exc)}
        run["region_posts"] = list(harness.region_posts)
        run["client_calls"] = list(client.calls)
        run["blocked"] = list(harness.blocked)
        run["harness_traceback"] = traceback.format_exc()[-2000:]
    finally:
        harness.stop()
        harness.restore_patches()
    run["failures"] = validate_run(run)
    run["ok"] = not run["failures"]
    # Keep the report lean: fixture data was only needed for validation.
    run.pop("fixture_data", None)
    return run


def main(argv=None):
    ap = argparse.ArgumentParser(description="Honeycomb macOS synthetic-native WKWebView probe")
    ap.add_argument("--mode", choices=["quick", "default", "both"], default="both")
    ap.add_argument("--writer", choices=["direct", "brief"], default="direct")
    ap.add_argument("--cases", default=None, help="comma-separated fixture names")
    ap.add_argument("--out-dir", default=None, help="temporary output dir (default: fresh mkdtemp)")
    ap.add_argument("--width", type=float, default=1440.0, help="viewport width in CSS px (default 1440)")
    ap.add_argument("--height", type=float, default=900.0, help="viewport height in CSS px (default 900)")
    ap.add_argument("--case-timeout", type=float, default=25.0)
    ap.add_argument("--stop-after-ms", type=float, default=180.0)
    ap.add_argument("--stop-wait-ms", type=float, default=2200.0)
    ap.add_argument("--slow-delay", type=float, default=0.25)
    args = ap.parse_args(argv)

    allowed = list(BRIEF_CASES.keys()) if args.writer == "brief" else ALL_CASES
    if args.cases is None:
        cases = allowed
    else:
        cases = [c.strip() for c in args.cases.split(",") if c.strip()]
    for case in cases:
        if case not in allowed:
            ap.error("unknown case %r (expected one of %s)" % (case, ", ".join(allowed)))
    modes = ["quick"] if args.writer == "brief" and args.mode == "both" else (["quick", "default"] if args.mode == "both" else [args.mode])

    capture_dir = os.path.abspath(args.out_dir or tempfile.mkdtemp(prefix="honeycomb-quick-probe-"))
    os.makedirs(capture_dir, exist_ok=True)

    command = " ".join([sys.executable] + sys.argv)
    report = {
        "ok": False,
        "synthetic": True,
        "timing_note": (
            "All timings are SYNTHETIC WKWebView timings only. The selection is a synthetic "
            "lasso dispatched inside a standalone non-activating WKWebView; they exclude real "
            "ScreenCaptureKit capture, OCR, permissions, and live provider/network time. "
            "Model output is deterministic fixture NDJSON over loopback."
        ),
        "command": command,
        "capture_dir": capture_dir,
        "viewport": {"width": args.width, "height": args.height},
        "modes": modes,
        "cases": cases,
        "limits": [],
        "runs": [],
    }

    if sys.platform != "darwin":
        report["limits"].append("macOS-only: platform is %s" % sys.platform)
        write_report(report, capture_dir)
        print(json.dumps({"ok": False, "limits": report["limits"], "capture_dir": capture_dir}, indent=2))
        return 1

    bin_dir = tempfile.mkdtemp(prefix="honeycomb-quick-probe-bin-")
    try:
        try:
            binary = compile_swift(bin_dir)
        except Exception as exc:
            report["limits"].append("swift compile blocked: %s" % exc)
            write_report(report, capture_dir)
            print(json.dumps({"ok": False, "limits": report["limits"], "capture_dir": capture_dir}, indent=2))
            return 1

        for mode in modes:
            for case in cases:
                report["runs"].append(run_case(binary, mode, case, capture_dir, args))
    finally:
        shutil.rmtree(bin_dir, ignore_errors=True)

    report["ok"] = all(r.get("ok") for r in report["runs"]) and bool(report["runs"])
    write_report(report, capture_dir)

    print("Honeycomb synthetic-native WKWebView quick probe (%gx%g)" % (args.width, args.height))
    print("  STATUS: %s" % ("PASS" if report["ok"] else "FAIL"))
    print("  capture dir: %s" % capture_dir)
    print("  report: %s" % os.path.join(capture_dir, "report.json"))
    for run in report["runs"]:
        probe = run.get("probe") or {}
        rendered = probe.get("rendered") or {}
        deltas = probe.get("deltas_ms") or {}
        posts = run.get("region_posts") or []
        quick_flags = [p.get("quick_explain") for p in posts if isinstance(p, dict)]
        print("  - %-7s %-8s %s | beats=%s svgs=%s compact=%s placement=%s | quick_explain=%s | region->final=%sms selection->snapshot=%sms" % (
            run["mode"], run["case"], "PASS" if run.get("ok") else "FAIL",
            rendered.get("beats"), rendered.get("svg_count"), rendered.get("compact"),
            rendered.get("placement"), quick_flags,
            deltas.get("region_ready_to_final_dom_ms"),
            deltas.get("selection_to_snapshot_done_ms"),
        ))
        for st in probe.get("range_states") or []:
            m = st.get("metrics") or {}
            parts = m.get("particles") or {}
            print("      state %-10s S=%-2s solute=%s/%s flux=%r(%s) labels=%r readouts=%r planning=%r snap=%s" % (
                st.get("label"), st.get("target"),
                _count_in(parts, "blocked", "left"), _count_in(parts, "blocked", "right"),
                (m.get("flux") or {}).get("text"), (m.get("flux") or {}).get("dir"),
                m.get("side_labels"), [r.get("text") for r in (m.get("readouts") or [])],
                {k: (m.get("planning") or {}).get(k) for k in ("region_fetches", "swarm_fetches")},
                os.path.basename((st.get("snapshot") or {}).get("path") or ""),
            ))
        for failure in run.get("failures") or []:
            print("      FAILURE: %s" % failure)
    return 0 if report["ok"] else 1


def write_report(report, capture_dir):
    path = os.path.join(capture_dir, "report.json")
    report["report_path"] = path
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(report, fh, indent=2, sort_keys=True)


if __name__ == "__main__":
    sys.exit(main())
