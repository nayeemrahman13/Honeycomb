"""Contract tests for the native macOS overlay (worker F).

These tests parse macos/HoneycombLens.swift as source (no build required) and, when
`swiftc` is available, compile the extracted pure projection helpers into a small
standalone harness to verify the crop->display projection at runtime.

Run from the repository root:
    python3 -m unittest discover -s tests/canvas/native -p 'test_*.py' -v
"""

from __future__ import annotations

import math
import os
import re
import shutil
import subprocess
import tempfile
import unittest

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
SWIFT_PATH = os.path.join(REPO_ROOT, "macos", "HoneycombLens.swift")

with open(SWIFT_PATH, "r", encoding="utf-8") as fh:
    SWIFT = fh.read()


def _round4(v: float) -> float:
    # Mirrors Swift's (v * 10000).rounded() / 10000 for the values used here.
    return round(v * 10000) / 10000


def project_crop_rect(local, crop):
    """Python mirror of ScreenReader.projectCropRect for independent expected values."""
    lx, ly, lw, lh = local
    cx, cy, cw, ch = crop
    vals = (lx, ly, lw, lh, cx, cy, cw, ch)
    if not all(math.isfinite(v) for v in vals):
        return None
    if cw <= 0 or ch <= 0 or lw <= 0 or lh <= 0:
        return None
    sx = cx + lx * cw
    sy = cy + ly * ch
    sw = lw * cw
    sh = lh * ch
    if not all(math.isfinite(v) for v in (sx, sy, sw, sh)):
        return None
    x0 = min(max(0.0, sx), 1.0)
    y0 = min(max(0.0, sy), 1.0)
    x1 = min(max(0.0, sx + sw), 1.0)
    y1 = min(max(0.0, sy + sh), 1.0)
    rx0, ry0 = _round4(x0), _round4(y0)
    rx1, ry1 = _round4(x1), _round4(y1)
    rw, rh = _round4(rx1 - rx0), _round4(ry1 - ry0)
    if rw <= 0 or rh <= 0:
        return None
    return (rx0, ry0, rw, rh)


# (name, local=(x,y,w,h), crop=(x,y,w,h), expected=(x,y,w,h) or None)
PROJECTION_CASES = [
    ("plan_example", (0.25, 0.2, 0.5, 0.1), (0.2, 0.3, 0.4, 0.5), (0.3, 0.4, 0.2, 0.05)),
    ("clipped_to_display", (0.0, 0.0, 1.0, 1.0), (0.9, 0.9, 0.2, 0.2), (0.9, 0.9, 0.1, 0.1)),
    ("local_overhang_clipped", (0.5, 0.5, 1.0, 1.0), (0.5, 0.5, 0.5, 0.5), (0.75, 0.75, 0.25, 0.25)),
    ("full_display_identity", (0.1, 0.2, 0.3, 0.4), (0.0, 0.0, 1.0, 1.0), (0.1, 0.2, 0.3, 0.4)),
    ("negative_origin_clipped", (-0.25, 0.0, 0.5, 0.5), (0.0, 0.0, 1.0, 1.0), (0.0, 0.0, 0.25, 0.5)),
    ("empty_local_w", (0.2, 0.2, 0.0, 0.1), (0.1, 0.1, 0.5, 0.5), None),
    ("empty_local_h", (0.2, 0.2, 0.1, 0.0), (0.1, 0.1, 0.5, 0.5), None),
    ("empty_crop_w", (0.2, 0.2, 0.1, 0.1), (0.1, 0.1, 0.0, 0.5), None),
    ("nan_local", (float("nan"), 0.2, 0.1, 0.1), (0.1, 0.1, 0.5, 0.5), None),
    ("inf_crop", (0.2, 0.2, 0.1, 0.1), (float("inf"), 0.1, 0.5, 0.5), None),
    ("negative_local_w", (0.2, 0.2, -0.1, 0.1), (0.1, 0.1, 0.5, 0.5), None),
    ("rounds_to_empty", (0.0, 0.0, 0.00001, 0.1), (0.1, 0.1, 0.1, 0.5), None),
    ("outside_display", (2.5, 2.5, 0.1, 0.1), (0.1, 0.1, 0.5, 0.5), None),
]


class NativeMenuTests(unittest.TestCase):
    def _menu_items(self):
        return re.findall(
            r'addItem\(withTitle:\s*"([^"]+)",\s*action:\s*#selector\((\w+)\)',
            SWIFT,
        )

    def test_p0_menu_labels_and_shortcuts(self):
        items = dict((action, title) for title, action in self._menu_items())
        expected = {
            "menuLasso": ("Circle to explain", "⌘⇧L"),
            "menuScan": ("Explain screen", "⌘⇧H"),
            "menuPaint": ("Draw", "⌘⇧P"),
            "menuAutopilot": ("Guided tour", "⌘⇧A"),
            "menuWatch": ("Watch for changes", None),
            "menuClear": ("Clear all", "⌘⇧X"),
        }
        for action, (label, shortcut) in expected.items():
            self.assertIn(action, items, f"missing menu item for {action}")
            title = items[action]
            self.assertIn(label, title, f"{action} title {title!r} should contain {label!r}")
            if shortcut:
                self.assertIn(shortcut, title, f"{action} title {title!r} must show {shortcut}")
        titles = [title for title, _ in self._menu_items()]
        expected_order = ["Circle to explain", "Explain screen", "Draw", "Guided tour", "Watch for changes", "Clear all"]
        positions = [next(i for i, t in enumerate(titles) if t.startswith(label)) for label in expected_order]
        self.assertEqual(positions, sorted(positions), f"P0 menu items out of order: {titles}")

    def test_old_labels_removed(self):
        for old in [
            "Swarm Scan Screen",
            "Swarm Screen",
            "Autopilot Guided Tour",
            "Paint Ink on Screen",
            "Clear All Paint",
            "Toggle Live Watch",
            "Circle to Explain",
        ]:
            self.assertNotIn(old, SWIFT, f"legacy menu label {old!r} still present")

    def test_menu_events_unchanged(self):
        mapping = {
            "menuScan": "scan",
            "menuAutopilot": "autopilot",
            "menuLasso": "lasso",
            "menuPaint": "paint",
            "menuWatch": "watch_toggle",
            "menuClear": "clear",
        }
        for handler, event in mapping.items():
            pattern = rf"func {handler}\(\)[^{{]*\{{([^}}]*)\}}"
            m = re.search(pattern, SWIFT)
            self.assertIsNotNone(m, f"{handler} not found")
            body = m.group(1)
            self.assertIn(f'"type": "{event}"', body, f"{handler} must emit type {event}")
            self.assertIn("sendToJS", body)

    def test_space_switch_clears_previous_desktop(self):
        self.assertRegex(SWIFT, r"NSWorkspace\.shared\.notificationCenter\.addObserver\(\s*self,\s*"
                         r"selector: #selector\(handleActiveSpaceChanged\(_:\)\),\s*"
                         r"name: NSWorkspace\.activeSpaceDidChangeNotification")
        handler = SWIFT.split("func handleActiveSpaceChanged(", 1)[1].split("}", 1)[0]
        self.assertIn("lastCaptureDisplayID = nil", handler)
        self.assertIn("menuClear()", handler)

    def test_clear_cancels_native_work(self):
        m = re.search(r"func menuClear\(\)[^{]*\{([^}]*)\}", SWIFT)
        self.assertIsNotNone(m)
        self.assertIn("resetInteractiveState()", m.group(1))
        self.assertIn('"type": "clear"', m.group(1))

    def test_hotkeys_preserved(self):
        expected = [
            (1, "kVK_ANSI_H"),
            (2, "kVK_ANSI_L"),
            (3, "kVK_ANSI_P"),
            (4, "kVK_ANSI_X"),
            (5, "kVK_ANSI_A"),
        ]
        for hid, key in expected:
            self.assertRegex(SWIFT, rf"\({hid},\s*UInt32\({key}\),")
        self.assertIn("case 1: menuScan()", SWIFT)
        self.assertIn("case 2: menuLasso()", SWIFT)
        self.assertIn("case 3: menuPaint()", SWIFT)
        self.assertIn("case 4: menuClear()", SWIFT)
        self.assertIn("case 5: menuAutopilot()", SWIFT)


class ProjectionSourceTests(unittest.TestCase):
    def test_formula_present_in_swift(self):
        begin = SWIFT.index("// F-TEST-BEGIN")
        end = SWIFT.index("// F-TEST-END")
        block = SWIFT[begin:end]
        for line in [
            "let sx = cx + lx * cw",
            "let sy = cy + ly * ch",
            "let sw = lw * cw",
            "let sh = lh * ch",
        ]:
            self.assertIn(line, block, f"projection formula line missing: {line}")
        self.assertNotIn("backingScaleFactor", block)

    def test_python_mirror_matches_expected(self):
        for name, local, crop, expected in PROJECTION_CASES:
            got = project_crop_rect(local, crop)
            if expected is None:
                self.assertIsNone(got, f"{name}: expected nil, got {got}")
            else:
                self.assertIsNotNone(got, f"{name}: expected {expected}, got nil")
                for g, e in zip(got, expected):
                    self.assertAlmostEqual(g, e, places=4, msg=f"{name}: {got} != {expected}")

    def test_plan_example_exact(self):
        self.assertEqual(project_crop_rect((0.25, 0.2, 0.5, 0.1), (0.2, 0.3, 0.4, 0.5)),
                         (0.3, 0.4, 0.2, 0.05))

    def test_projection_independent_of_backing_scale(self):
        # No capture/projection path may multiply normalized values by the Retina scale.
        self.assertEqual(SWIFT.count("backingScaleFactor"), 1,
                         "backingScaleFactor should only appear in the screen_resized event")
        self.assertNotIn("backingScaleFactor", SWIFT[SWIFT.index("static func runVisionOCR"):SWIFT.index("static func detectFreeZones")])
        self.assertIn("cfg.width = scDisplay.width", SWIFT)
        self.assertIn("cfg.height = scDisplay.height", SWIFT)

    def test_vision_vertical_flip_stays_in_run_vision_ocr(self):
        ocr_start = SWIFT.index("static func runVisionOCR")
        ocr_end = SWIFT.index("// MARK: Pure coordinate projection", ocr_start)
        ocr = SWIFT[ocr_start:ocr_end]
        self.assertIn("1.0 - bb.origin.y - bb.size.height", ocr)
        self.assertIn('id: "o\\(idx)"', ocr)
        # Projection helpers do not flip vertically again.
        proj = SWIFT[SWIFT.index("// F-TEST-BEGIN"):SWIFT.index("// F-TEST-END")]
        self.assertNotIn("1.0 -", proj)

    def test_projected_blocks_preserve_ids_and_text(self):
        m = re.search(r"static func projectBlocks\(.*?\n    \}", SWIFT, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        self.assertIn("id: b.id", body)
        self.assertIn("text: b.text", body)
        self.assertIn("projectCropRect(local: local, crop: crop)", body)

    def test_swift_harness(self):
        swiftc = shutil.which("swiftc")
        if not swiftc:
            self.skipTest("swiftc not available; skipping runtime projection harness")
        begin = SWIFT.index("// F-TEST-BEGIN") + len("// F-TEST-BEGIN")
        end = SWIFT.index("// F-TEST-END")
        extracted = SWIFT[begin:end]

        def swift_rect(t):
            return ("CGRect(x: %s, y: %s, width: %s, height: %s)" % tuple(
                "Double.nan" if (isinstance(v, float) and math.isnan(v))
                else ("Double.infinity" if (isinstance(v, float) and math.isinf(v)) else repr(float(v)))
                for v in t
            ))

        lines = [
            "import Foundation",
            "import CoreGraphics",
            "enum ProjectionUnderTest {",
            extracted,
            "}",
            "func fmt(_ r: CGRect?) -> String {",
            '    guard let r else { return "nil" }',
            '    return String(format: "%.4f,%.4f,%.4f,%.4f", r.origin.x, r.origin.y, r.size.width, r.size.height)',
            "}",
        ]
        for i, (name, local, crop, _expected) in enumerate(PROJECTION_CASES):
            lines.append(
                f'print("{i}:" + fmt(ProjectionUnderTest.projectCropRect(local: {swift_rect(local)}, crop: {swift_rect(crop)})))'
            )
        harness = "\n".join(lines) + "\n"
        with tempfile.TemporaryDirectory() as tmp:
            src = os.path.join(tmp, "harness.swift")
            exe = os.path.join(tmp, "harness")
            with open(src, "w", encoding="utf-8") as fh:
                fh.write(harness)
            compile_proc = subprocess.run(
                [swiftc, "-O", src, "-o", exe],
                capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(compile_proc.returncode, 0,
                             f"harness compile failed:\n{compile_proc.stderr}")
            run_proc = subprocess.run([exe], capture_output=True, text=True, timeout=30)
            self.assertEqual(run_proc.returncode, 0, run_proc.stderr)
        results = {}
        for line in run_proc.stdout.strip().splitlines():
            idx, value = line.split(":", 1)
            results[int(idx)] = value
        for i, (name, _local, _crop, expected) in enumerate(PROJECTION_CASES):
            got = results.get(i)
            if expected is None:
                self.assertEqual(got, "nil", f"{name}: swift returned {got}")
            else:
                want = ",".join(f"{v:.4f}" for v in expected)
                self.assertEqual(got, want, f"{name}: swift returned {got}, expected {want}")


class PayloadTests(unittest.TestCase):
    def _send_block(self, event_type: str) -> str:
        marker = f'"type": "{event_type}"'
        idx = SWIFT.index(marker)
        # Find the enclosing sendToJS([ ... ]) call.
        start = SWIFT.rindex("sendToJS([", 0, idx)
        end = SWIFT.index("])", idx)
        return SWIFT[start:end]

    def test_region_ready_fields(self):
        block = self._send_block("region_ready")
        for key in [
            "crop_b64", "crop_rect", "ocr_text", "prompt", "has_user_ink", "request_id",
            "display_id", "generation", "geometry", "ocr_blocks",
        ]:
            self.assertIn(f'"{key}"', block, f"region_ready missing {key}")

    def test_snapshot_ready_fields(self):
        block = self._send_block("snapshot_ready")
        for key in [
            "snapshot_id", "prompt", "purpose", "request_id", "ocr_count",
            "display_id", "generation", "geometry", "ocr_blocks",
        ]:
            self.assertIn(f'"{key}"', block, f"snapshot_ready missing {key}")

    def test_geometry_payload_shape(self):
        m = re.search(r"static func geometryPayload\(.*?\n    \}", SWIFT, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        for key in ['"display_id"', '"generation"', '"blocks"', '"occupancy"', '"free_zones"', '"pointer"']:
            self.assertIn(key, body, f"geometryPayload missing {key}")
        # geometry.blocks carries rectangles only, never text.
        self.assertNotIn('"text"', body)

    def test_region_geometry_contains_no_surrounding_text(self):
        start = SWIFT.index("private func captureAndSendRegion")
        end = SWIFT.index("private func uploadSnapshot", start)
        region = SWIFT[start:end]
        # Only the projected crop blocks are converted with text (ocr_blocks); surrounding
        # screen blocks contribute rects only, under a separate key namespace.
        self.assertIn('"ocr_blocks": ScreenReader.ocrDicts(projected)', region)
        self.assertNotIn("ocrDicts(screenBlocks)", region)
        self.assertIn('blocksMap["bg_\\(b.id)"] = ScreenReader.rectDict(r)', region)
        # No surrounding pixels leave the machine: only the crop is encoded/sent.
        self.assertEqual(region.count("resizeAndEncodeJPEG"), 1)
        self.assertIn("image: cropped", region)
        self.assertNotIn("image: cgImg, maxWidth", region)
        # Surrounding blocks overlapping the crop are skipped.
        self.assertIn("if r.intersects(normCrop) { continue }", region)

    def test_snapshot_geometry_uses_full_screen_blocks(self):
        start = SWIFT.index("private func captureAndUploadFullScreen")
        end = SWIFT.index("private func captureAndSendRegion", start)
        snap = SWIFT[start:end]
        self.assertIn('"ocr_blocks": ScreenReader.ocrDicts(ocrBlocks)', snap)
        self.assertIn("blocksMap[b.id] = ScreenReader.rectDict(r)", snap)
        self.assertIn("freeZones.map { CGRect(x: $0.x, y: $0.y, width: $0.w, height: $0.h) }", snap)


class GenerationAndDisplayTests(unittest.TestCase):
    def test_generation_invalidated_on_clear_and_display_switch(self):
        inv = re.search(r"private func invalidatePendingWork\(\) \{(.*?)\n    \}", SWIFT, re.S)
        self.assertIsNotNone(inv)
        self.assertIn("sessionEpoch &+= 1", inv.group(1))
        self.assertIn("captureGeneration &+= 1", inv.group(1))

        align = re.search(r"private func alignToMouseScreen\(\) \{(.*?)\n    \}", SWIFT, re.S)
        self.assertIsNotNone(align)
        body = align.group(0)
        self.assertIn("captureGeneration &+= 1", body)
        self.assertIn("lastCaptureDisplayID = nil", body)

        nxt = re.search(r"private func nextCaptureGeneration\(\) -> UInt64 \{(.*?)\n    \}", SWIFT, re.S)
        self.assertIsNotNone(nxt)
        self.assertIn("captureGeneration &+= 1", nxt.group(1))

    def test_superseding_requests_bump_generation_and_check_it(self):
        self.assertGreaterEqual(SWIFT.count("nextCaptureGeneration()"), 3)
        self.assertIn("private func isCurrentCapture(epoch: UInt64, generation: UInt64) -> Bool", SWIFT)
        self.assertIn("epoch == sessionEpoch && generation == captureGeneration", SWIFT)
        # Both capture paths guard every await boundary with the combined check.
        self.assertGreaterEqual(SWIFT.count("isCurrentCapture(epoch: epoch, generation: generation)"), 8)

    def test_pointer_is_top_left_normalized(self):
        m = re.search(r"private func normalizedPointer\(on screen: NSScreen\) -> CGPoint\? \{(.*?)\n    \}", SWIFT, re.S)
        self.assertIsNotNone(m)
        body = m.group(1)
        self.assertIn("(loc.x - frame.origin.x) / frame.width", body)
        self.assertIn("(frame.maxY - loc.y) / frame.height", body)
        self.assertIn("(0.0...1.0).contains(x)", body)
        self.assertIn("(0.0...1.0).contains(y)", body)


class SecurityAndCaptureTests(unittest.TestCase):
    def test_bridge_and_navigation_checks_preserved(self):
        self.assertIn("private static func isTrustedMessage(_ message: WKScriptMessage) -> Bool", SWIFT)
        self.assertIn("guard Self.isTrustedMessage(message) else {", SWIFT)
        self.assertIn("private nonisolated static func isAllowedNavigation(_ url: URL?) -> Bool", SWIFT)
        self.assertIn("allowedNavigationHosts: Set<String> = [\"127.0.0.1\"]", SWIFT)
        self.assertIn("private static func normalizedCrop(_ d: [String: Any]) -> CGRect?", SWIFT)

    def test_capture_exclusion_and_no_display_fallback(self):
        self.assertIn("throw NSError(domain: \"Honeycomb\", code: 1", SWIFT)
        self.assertIn("excludingApplications: myApps", SWIFT)
        self.assertIn("$0.windowID == excludeWindowID || $0.owningApplication?.processID == myPID", SWIFT)
        self.assertIn("hitRegions", SWIFT)
        self.assertIn("win.ignoresMouseEvents = true", SWIFT)
        self.assertIn("guard axTrusted && postTrusted else", SWIFT)
        self.assertIn("guard lastCaptureDisplayID == dispID else", SWIFT)

    def test_multiple_display_identity(self):
        self.assertIn("static func displayID(for screen: NSScreen) -> CGDirectDisplayID", SWIFT)
        self.assertIn("private var activeDisplayID: CGDirectDisplayID?", SWIFT)
        self.assertIn("activeDisplayID = ScreenReader.displayID(for: target)", SWIFT)
        self.assertIn("activeDisplayID = ScreenReader.displayID(for: screen)", SWIFT)
        self.assertIn('"display_id": Int(dispID)', SWIFT)

    def test_region_uses_window_aware_capture(self):
        start = SWIFT.index("private func captureAndSendRegion")
        end = SWIFT.index("private func uploadSnapshot", start)
        region = SWIFT[start:end]
        self.assertIn("ScreenReader.captureDisplayWithWindows", region)
        self.assertIn("capture.appWindowRects", region)
        self.assertIn("ScreenReader.detectFreeZones", region)

    def test_watch_shares_capture_slot(self):
        start = SWIFT.index("private func pollWatchDiff")
        end = SWIFT.index("// MARK: Safe OS Computer-Use Actuator", start)
        watch = SWIFT[start:end]
        self.assertIn("captureInFlight = true", watch)
        self.assertIn("captureInFlight = false", watch)
        self.assertIn("nextCaptureGeneration()", watch)


class OverlapLocalWorkTests(unittest.TestCase):
    """LENS_DIAGRAM_PLAN §2 experiment 1: the authorized crop preparation and the
    surrounding free-space computation run concurrently; the request (region_ready)
    starts as soon as the crop is ready, and the late geometry is matched by source,
    display and capture generation with verified placement only."""

    def _region_span(self) -> str:
        start = SWIFT.index("private func captureAndSendRegion")
        end = SWIFT.index("private func uploadSnapshot", start)
        return SWIFT[start:end]

    def test_crop_and_free_space_run_concurrently(self):
        region = self._region_span()
        self.assertIn("async let cropOutcome = Self.prepareAuthorizedCrop", region)
        self.assertIn("async let surrounding = Self.computeSurroundingFreeSpace", region)
        # Both helpers are nonisolated, so the child tasks genuinely overlap off the
        # main actor instead of serializing on it.
        self.assertIn("private nonisolated static func prepareAuthorizedCrop", region)
        self.assertIn("private nonisolated static func computeSurroundingFreeSpace", region)

    def test_request_starts_when_crop_is_ready(self):
        region = self._region_span()
        crop_ready = region.index("let outcome = await cropOutcome")
        region_ready = region.index('"type": "region_ready"')
        late_await = region.index("let late = await surrounding")
        # region_ready is sent as soon as the crop is prepared...
        self.assertLess(crop_ready, region_ready,
                        "region_ready must be sent after the crop is ready")
        # ...and before waiting for the surrounding free-space computation.
        self.assertLess(region_ready, late_await,
                        "the request (region_ready) must start before awaiting free-space geometry")

    def test_region_ready_carries_crop_only_geometry(self):
        region = self._region_span()
        # Free zones are empty in the region_ready geometry: surrounding occupancy and
        # zones are not known yet and arrive later via region_geometry.
        self.assertIn("freeZones: [],", region)
        self.assertLess(region.index("freeZones: [],"),
                        region.index('"type": "region_ready"'))
        # The crop blocks it does carry are the authorized, projected ones: projection
        # happens once inside the crop-prep child task, and the blocks bound before
        # region_ready flows from that result.
        self.assertLess(region.index("guard let projected = outcome.projected"),
                        region.index('"type": "region_ready"'))
        prep = re.search(r"private nonisolated static func prepareAuthorizedCrop\(.*?\n    \}", region, re.S)
        self.assertIsNotNone(prep)
        self.assertIn("ScreenReader.projectBlocks(cropBlocks, fromCrop: normCrop)", prep.group(0))

    def test_late_geometry_matched_by_source_display_generation(self):
        region = self._region_span()
        late = region[region.index('"type": "region_geometry"'):]
        for key in ['"request_id"', '"display_id"', '"generation"', '"geometry"', '"source_window_id"']:
            self.assertIn(key, late, f"region_geometry missing {key}")

    def test_late_geometry_verified_before_send(self):
        region = self._region_span()
        late_await = region.index("let late = await surrounding")
        guard_pos = region.index("isCurrentCapture(epoch: epoch, generation: generation)", late_await)
        send_pos = region.index("sendLateRegionGeometry(", late_await)
        # The capture generation is re-verified after the concurrent free-space
        # computation finishes and before the late geometry is delivered: verified
        # placement only, stale geometry is dropped.
        self.assertLess(late_await, guard_pos)
        self.assertLess(guard_pos, send_pos,
                        "generation must be re-verified before late geometry is sent")

    def test_late_geometry_keeps_surrounding_text_local(self):
        region = self._region_span()
        m = re.search(r"private func sendLateRegionGeometry\(.*?\n    \}", region, re.S)
        self.assertIsNotNone(m, "sendLateRegionGeometry not found in region span")
        body = m.group(0)
        # Surrounding rects only, namespaced, never text, never overlapping the crop.
        self.assertIn('blocksMap["bg_\\(b.id)"] = ScreenReader.rectDict(r)', body)
        self.assertIn("if r.intersects(normCrop) { continue }", body)
        self.assertNotIn("ocrDicts", body)
        # Ink zones ride along with the surrounding geometry, same shape as before.
        self.assertIn('geometry["ink_zones"]', body)

    def test_region_geometry_event_unchanged_other_events(self):
        # The new event is additive: the bridge event names the native tests pin
        # (region_ready, snapshot_ready, source_moved, source_lost) stay untouched.
        for event in ["region_ready", "snapshot_ready", "source_moved", "source_lost"]:
            self.assertIn(f'"type": "{event}"', SWIFT)


if __name__ == "__main__":
    unittest.main()
