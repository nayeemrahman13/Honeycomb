"""Offline unit tests for Honeycomb Lens swarm_engine.py (zero network calls)."""
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
import xml.etree.ElementTree as ET

from svg_lint import lint_svg
import render
import swarm_engine as se


QUICK_OBJECTS_DATA = {
    "app_context": "Preview PDF: FlashAttention paper",
    "objects": [
        {
            "term": "FlashAttention SRAM Tiling",
            "x": 0.24, "y": 0.22, "w": 0.42, "h": 0.14,
            "tag": "Core speedup",
            "quick_explain": "Tiles Q, K, V into fast on-chip SRAM so the N x N matrix never hits HBM.",
            "metric": "19 TB/s SRAM",
            "color": "amber",
            "style": "bracket",
            "hero": True,
            "excerpt": "Tiles Q, K, V into fast on-chip SRAM to avoid O(N^2) HBM reads.",
        },
        {
            "term": "HBM Bandwidth",
            "x": 0.24, "y": 0.40, "w": 0.30, "h": 0.05,
            "tag": "Bottleneck",
            "quick_explain": "Slow off-chip memory is the real limit for attention, not FLOPs.",
            "metric": "1.5 TB/s",
            "color": "vermilion",
            "style": "underline",
            "hero": False,
            "excerpt": "HBM bandwidth (1.5 TB/s) is ~12x slower than SRAM.",
        },
        {
            "term": "Online Softmax Rescaling",
            "x": 0.24, "y": 0.48, "w": 0.42, "h": 0.10,
            "tag": "Exactness trick",
            "quick_explain": "Running max and sum let each block rescale prior output exactly.",
            "metric": "Exact",
            "color": "cobalt",
            "style": "halo",
            "hero": True,
            "excerpt": "Tracks running max m_i and denominator l_i per block.",
        },
    ],
}


class _FakeSwarmClient:
    """Deterministic in-memory mock of SwarmNexusClient for SSE pipeline tests."""

    def __init__(self):
        self.calls = []
        self.stream_calls = []
        self._lock = threading.Lock()

    def chat_json_stream(self, messages, response_format, max_tokens=560, on_chunk=None):
        """Replays the canned JSON in small token-like deltas, like a real SSE stream."""
        res = self.chat_json(messages, response_format, max_tokens)
        with self._lock:
            self.stream_calls.append(response_format["json_schema"]["name"])
        text = json.dumps(res["data"], ensure_ascii=False)
        buf = ""
        for i in range(0, len(text), 7):
            delta = text[i : i + 7]
            buf += delta
            if on_chunk is not None:
                on_chunk(buf, delta)
        return res

    def chat_json(self, messages, response_format, max_tokens=450):
        schema_name = response_format["json_schema"]["name"]
        with self._lock:
            self.calls.append(schema_name)
        if schema_name == "QuickObjects":
            data = json.loads(json.dumps(QUICK_OBJECTS_DATA))
        elif schema_name == "ScreenVisionMap":
            data = {
                "app_context": "Preview PDF showing FlashAttention paper",
                "summary": "Explains IO-aware attention tiling between SRAM and HBM.",
                "free_zones": [
                    {"x": 0.75, "y": 0.08, "w": 0.23, "h": 0.76, "label": "Right margin"},
                ],
                "targets": [
                    {
                        "term": "FlashAttention SRAM Tiling",
                        "x": 0.24,
                        "y": 0.22,
                        "w": 0.42,
                        "h": 0.14,
                        "excerpt": "Tiles Q, K, V into fast on-chip SRAM to avoid O(N^2) HBM reads.",
                        "why": "Core hardware speedup mechanism",
                    },
                    {
                        "term": "Online Softmax Rescaling",
                        "x": 0.24,
                        "y": 0.48,
                        "w": 0.42,
                        "h": 0.10,
                        "excerpt": "Tracks running max m_i and denominator l_i per block.",
                        "why": "Enables exact attention without full matrix",
                    },
                ],
            }
        elif schema_name == "OcrConceptSelection":
            data = {
                "concepts": [
                    {
                        "term": "FlashAttention SRAM Tiling",
                        "ocr_ids": ["o1", "o2"],
                        "excerpt": "Tiles Q, K, V blocks into SRAM (19 TB/s) instead of HBM (1.5 TB/s).",
                        "why": "Exact OCR anchor",
                    }
                ]
            }
        elif schema_name == "InkAnnotationPlan":
            data = {
                "annotations": [
                    {
                        "style": "bracket",
                        "color": "amber",
                        "x": 0.24,
                        "y": 0.22,
                        "w": 0.42,
                        "h": 0.12,
                        "tag": "SRAM Tiling",
                        "note": "Avoids HBM bottleneck",
                    },
                    {
                        "style": "underline",
                        "color": "cobalt",
                        "x": 0.24,
                        "y": 0.48,
                        "w": 0.35,
                        "h": 0.05,
                        "tag": "Online Softmax",
                        "note": "Exact blockwise rescale",
                    },
                ]
            }
        elif schema_name == "PitfallPlan":
            data = {
                "insights": [
                    {
                        "title": "Exact, not approximate",
                        "insight": "FlashAttention computes exact softmax attention, not a low-rank approximation.",
                        "x": 0.26,
                        "y": 0.36,
                        "severity": "gotcha",
                        "followups": ["How does backprop recompute P_ij?"],
                    }
                ]
            }
        elif schema_name == "CardEnrichment":
            data = {
                "takeaway": "SRAM is 12x faster than HBM, so tiling cuts memory traffic 5-9x.",
                "misconception_check": "It does not approximate attention; online rescaling keeps it exact.",
                "drill_prompts": ["Show backprop recomputation", "Compare HBM vs SRAM latency"],
            }
        elif schema_name == "RegionVisionPlan":
            data = {
                "term": "Online Softmax Update",
                "extracted_content": "O_new = diag(l_new)^-1 (...)",
                "app_context": "PDF Equation",
                "explanation_seed": "Rescales previous output accumulator whenever a new block max is found.",
                "user_ink_intent": "User circled Equation 1 in amber ink",
            }
        elif schema_name == "RegionInkPlan":
            data = {
                "pins": [
                    {"label": "Running Max m_i", "note": "Prevents exp overflow", "x": 0.3, "y": 0.4, "color": "amber"},
                    {"label": "Normalizer l_i", "note": "Rescales old sum", "x": 0.7, "y": 0.5, "color": "cobalt"},
                ]
            }
        elif schema_name == "ComputerUseActionPlan":
            data = {
                "action": "spotlight",
                "x": 0.42,
                "y": 0.32,
                "scroll_dy": 0,
                "narration": "Spotlighting the online softmax tiling equation.",
                "target_term": "Online Softmax Tiling",
                "target_rect": {"x": 0.25, "y": 0.26, "w": 0.40, "h": 0.12},
                "excerpt": "Rescales partial softmax blocks inside fast SRAM.",
                "reason": "Key equation in the paper",
            }
        else:
            # RichDiagramPlan
            data = {
                "kind": "FLOW",
                "theme": "compute",
                "subtitle": "Tile Q, K, V in SRAM to bypass slow HBM traffic",
                "items": [
                    {"label": "Load Tile", "body": "Fetch small Q_i, K_j, V_j blocks from HBM to 19 TB/s SRAM.", "icon": "chip", "stat": "19 TB/s"},
                    {"label": "Online Softmax", "body": "Update running max m_i and sum l_i without writing S to HBM.", "icon": "spark", "stat": "Exact"},
                    {"label": "Write Output", "body": "Accumulate rescaled O_i back to HBM once per outer loop.", "icon": "bolt", "stat": "5-9x less I/O"},
                ],
                "modes": [],
                "gauges": [],
            }
        return {
            "data": data,
            "model": "deepseek-v4p1-flash-1214-ultrafast",
            "elapsed_ms": 120.0,
            "prompt_tokens": 180,
            "completion_tokens": 90,
            "total_tokens": 270,
            "tok_per_s": 750.0,
        }


class _LegacyFakeClient(_FakeSwarmClient):
    """Non-streaming client whose quick scan finds nothing → exercises chat_json + legacy fallback."""

    chat_json_stream = None

    def chat_json(self, messages, response_format, max_tokens=450):
        if response_format["json_schema"]["name"] == "QuickObjects":
            with self._lock:
                self.calls.append("QuickObjects")
            return {
                "data": {"app_context": "Unknown", "objects": []},
                "model": "auto",
                "elapsed_ms": 50.0,
                "prompt_tokens": 100,
                "completion_tokens": 10,
                "total_tokens": 110,
                "tok_per_s": 200.0,
            }
        return super().chat_json(messages, response_format, max_tokens)


_SCREEN_KW = dict(
    image_b64="AAAA",
    mime="image/jpeg",
    ocr_blocks=[
        {"id": "o1", "text": "FlashAttention", "x": 0.24, "y": 0.22, "w": 0.3, "h": 0.04},
        {"id": "o2", "text": "SRAM Tiling", "x": 0.24, "y": 0.27, "w": 0.3, "h": 0.04},
    ],
    free_zones=[{"x": 0.75, "y": 0.08, "w": 0.23, "h": 0.76, "label": "Right"}],
    max_cards=4,
)


class TestStreamingJsonExtraction(unittest.TestCase):
    def test_extract_complete_json_string_waits_for_closing_quote(self):
        self.assertIsNone(se._extract_complete_json_string('{"kind": "FL', "kind"))
        self.assertEqual(se._extract_complete_json_string('{"kind": "FLOW", "the', "kind"), "FLOW")
        # Escaped quotes inside the value, and nested keys never match at top level.
        buf = '{"items": [{"kind": "nested"}], "subtitle": "say \\"hi\\"", "kind": "CYCLE"'
        self.assertEqual(se._extract_complete_json_string(buf, "subtitle"), 'say "hi"')
        self.assertEqual(se._extract_complete_json_string(buf, "kind"), "CYCLE")
        self.assertIsNone(se._extract_complete_json_string("", "kind"))

    def test_extract_completed_array_objects_progressive(self):
        text = json.dumps(QUICK_OBJECTS_DATA)
        seen_counts = []
        for i in range(1, len(text) + 1):
            objs = se._extract_completed_array_objects(text[:i], "objects")
            if not seen_counts or seen_counts[-1] != len(objs):
                seen_counts.append(len(objs))
        # Objects appear one at a time, monotonically, ending with all 3.
        self.assertEqual(seen_counts, [0, 1, 2, 3])
        full = se._extract_completed_array_objects(text, "objects")
        self.assertEqual([o["term"] for o in full], [o["term"] for o in QUICK_OBJECTS_DATA["objects"]])

    def test_extract_completed_array_objects_ignores_braces_in_strings(self):
        buf = '{"objects": [{"term": "a}b{", "x": 1}, {"term": "unfinished'
        objs = se._extract_completed_array_objects(buf, "objects")
        self.assertEqual(objs, [{"term": "a}b{", "x": 1}])
        self.assertEqual(se._extract_completed_array_objects('{"objects": "nope"}', "objects"), [])
        self.assertEqual(se._extract_completed_array_objects('{"other": [{"a": 1}]}', "objects"), [])

    def test_validate_quick_object_clamps(self):
        obj = se.validate_quick_object(
            {"term": "X", "x": 1.7, "y": -3, "w": 9, "h": 9, "color": "pink", "style": "zigzag", "hero": "true"}, 2
        )
        self.assertEqual(obj["index"], 2)
        self.assertEqual(obj["color"], "amber")
        self.assertEqual(obj["style"], "bracket")
        self.assertTrue(obj["hero"])
        r = obj["anchor_rect"]
        self.assertLessEqual(r["x"] + r["w"], 1.0001)
        self.assertLessEqual(r["y"] + r["h"], 1.0001)
        self.assertIsNone(se.validate_quick_object({"term": "  "}))
        self.assertIn("QuickObjects", json.dumps(se.QUICK_OBJECTS_SCHEMA))


class TestSwarmEngine(unittest.TestCase):
    def test_snapshot_store_put_get_evict(self):
        store = se.SnapshotStore(max_items=2, ttl_seconds=60.0)
        s1 = store.put("abc", width=100, height=80)
        s2 = store.put("def", width=200, height=160)
        self.assertEqual(store.get(s1)["image_b64"], "abc")
        s3 = store.put("ghi", width=300, height=200)
        # s2 was least recently used (s1 was accessed right before s3)
        self.assertIsNone(store.get(s2))
        self.assertIsNotNone(store.get(s1))
        self.assertIsNotNone(store.get(s3))

    def test_fuse_targets_snaps_ocr_and_deduplicates(self):
        ocr_blocks = [
            {"id": "o1", "text": "FlashAttention SRAM", "x": 0.20, "y": 0.20, "w": 0.20, "h": 0.04},
            {"id": "o2", "text": "Tiling mechanism", "x": 0.20, "y": 0.25, "w": 0.25, "h": 0.04},
        ]
        ocr_concepts = [
            {"term": "FlashAttention SRAM Tiling", "ocr_ids": ["o1", "o2"], "excerpt": "Tiles in SRAM", "why": "Fast"},
        ]
        vision_targets = [
            {"term": "FlashAttention SRAM Tiling", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2, "excerpt": "dup", "why": "dup"},
            {"term": "Backward Recomputation", "x": 0.22, "y": 0.62, "w": 0.4, "h": 0.08, "excerpt": "Recomputes P", "why": "Memory"},
        ]
        fused = se.fuse_targets(vision_targets, ocr_concepts, ocr_blocks, max_cards=4)
        self.assertEqual(len(fused), 2)
        self.assertEqual(fused[0]["source"], "ocr+vision")
        self.assertAlmostEqual(fused[0]["x"], 0.20, places=3)
        self.assertAlmostEqual(fused[0]["h"], 0.09, places=3)
        self.assertEqual(fused[1]["term"], "Backward Recomputation")

    def test_allocate_screen_slots_non_overlapping(self):
        free_zones = [{"x": 0.74, "y": 0.06, "w": 0.24, "h": 0.78, "label": "Right"}]
        targets = [
            {"term": "A", "x": 0.25, "y": 0.15, "w": 0.3, "h": 0.08},
            {"term": "B", "x": 0.25, "y": 0.45, "w": 0.3, "h": 0.08},
            {"term": "C", "x": 0.25, "y": 0.70, "w": 0.3, "h": 0.08},
        ]
        slots = se.allocate_screen_slots(free_zones, targets)
        self.assertEqual(len(slots), 3)
        for s in slots:
            self.assertGreaterEqual(s["y"], 0.05)
            self.assertLessEqual(s["y"] + s["h"], 0.86)

    def test_stream_screen_swarm_sse_events_and_lint(self):
        fake = _FakeSwarmClient()
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=fake, **_SCREEN_KW)
        ev_names = [n for n, _ in events]
        self.assertEqual(ev_names[0], "scan_pulse")
        self.assertEqual(events[0][1]["elapsed_ms"], 0.0)
        for name in (
            "agent_start", "agent_done", "quick_object", "ink_layer", "insights", "plan_ready",
            "rig_frame", "rig_step", "diagram_card", "card_enrichment",
        ):
            self.assertIn(name, ev_names)
        self.assertEqual(ev_names[-1], "swarm_done")
        # Quick scan + ink + pitfall (wave 1) + 2 hero objects * (rig + critic) = 7 total agents
        self.assertEqual(out["stats"]["total_agents"], 7)
        self.assertEqual(len(out["cards"]), 2)
        for c in out["cards"]:
            self.assertTrue(c["lint_ok"], f"Lint failed: {c.get('lint_violations')}")
            self.assertEqual(lint_svg(c["svg_inline"]), [])
        self.assertIn("QuickObjects", fake.stream_calls)
        self.assertIn("RichDiagramPlan", fake.stream_calls)

    def test_screen_swarm_quick_objects_stream_and_hero_rigs(self):
        fake = _FakeSwarmClient()
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=fake, **_SCREEN_KW)
        quick = [p for n, p in events if n == "quick_object"]
        self.assertEqual([q["object_id"] for q in quick], ["obj-1", "obj-2", "obj-3"])
        self.assertEqual([q["index"] for q in quick], [0, 1, 2])
        required = {
            "object_id", "index", "term", "tag", "quick_explain", "metric", "color", "style",
            "hero", "anchor_rect", "slot", "elapsed_ms",
        }
        for q in quick:
            self.assertTrue(required.issubset(q), required - set(q))
            r = q["anchor_rect"]
            self.assertGreaterEqual(r["x"], 0.0)
            self.assertLessEqual(r["x"] + r["w"], 1.0001)
            self.assertLessEqual(r["y"] + r["h"], 1.0001)
        # Slots must not overlap each other.
        slots = [q["slot"] for q in quick]
        for i in range(len(slots)):
            for j in range(i + 1, len(slots)):
                self.assertFalse(se._rects_overlap(slots[i], slots[j], pad=0.0), (slots[i], slots[j]))

        # The 2 hero objects (obj-1, obj-3) get rigs, not the non-hero obj-2.
        hero_ids = {"obj-1", "obj-3"}
        cards = [p for n, p in events if n == "diagram_card"]
        self.assertEqual({c["object_id"] for c in cards}, hero_ids)
        self.assertEqual({c["object_id"] for c in out["cards"]}, hero_ids)
        enrich = [p for n, p in events if n == "card_enrichment"]
        self.assertEqual({e["object_id"] for e in enrich}, hero_ids)

        # Per hero: rig_frame precedes every rig_step, which precede its diagram_card.
        for oid in hero_ids:
            seq = [(n, p) for n, p in events if n in ("rig_frame", "rig_step", "diagram_card") and p.get("object_id") == oid]
            names = [n for n, _ in seq]
            self.assertEqual(names[0], "rig_frame")
            self.assertEqual(names.count("rig_frame"), 1)
            self.assertEqual(names[-1], "diagram_card")
            steps = [p for n, p in seq if n == "rig_step"]
            self.assertEqual([s["step_index"] for s in steps], [0, 1, 2])
            self.assertEqual([s["items_so_far"] for s in steps], [1, 2, 3])
            frame = seq[0][1]
            self.assertEqual(frame["kind"], "FLOW")
            self.assertEqual(frame["theme"], "compute")
            self.assertIn("<svg", frame["svg_inline"])
            for s in steps:
                self.assertIn("<svg", s["svg_inline"])
                self.assertEqual(lint_svg(s["svg_inline"]), [], f"rig_step lint: {s['step_index']}")
            card = seq[-1][1]
            self.assertTrue(card["lint_ok"])
            self.assertEqual(card["lint_violations"], [])
            self.assertEqual(lint_svg(card["svg_inline"]), [])

        # First quick_object arrives before any diagram_card, and plan_ready precedes swarm_done.
        names = [n for n, _ in events]
        self.assertLess(names.index("quick_object"), names.index("diagram_card"))
        self.assertLess(names.index("plan_ready"), names.index("swarm_done"))
        done = events[-1][1]
        self.assertIsNotNone(done["ttfpo_ms"])
        self.assertEqual(done["quick_objects"], 3)
        self.assertEqual(out["ttfpo_ms"], done["ttfpo_ms"])
        plan = next(p for n, p in events if n == "plan_ready")
        self.assertEqual(len(plan["quick_objects"]), 3)
        self.assertEqual(plan["app_context"], QUICK_OBJECTS_DATA["app_context"])

    def test_screen_swarm_legacy_fallback_without_streaming(self):
        fake = _LegacyFakeClient()
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=fake, **_SCREEN_KW)
        names = [n for n, _ in events]
        self.assertEqual(names[0], "scan_pulse")
        self.assertEqual(names[-1], "swarm_done")
        self.assertIn("ScreenVisionMap", fake.calls)
        self.assertIn("OcrConceptSelection", fake.calls)
        # Quick scan (empty) + vision + ocr + ink + pitfall + 2 fused targets * (rig + critic) = 9
        self.assertEqual(out["stats"]["total_agents"], 9)
        self.assertEqual(len(out["cards"]), 2)
        self.assertEqual(names.count("quick_object"), 2)
        # Non-streaming rigs still replay rig_frame + rig_step before the final card.
        self.assertEqual(names.count("rig_frame"), 2)
        self.assertEqual(names.count("rig_step"), 6)
        for c in out["cards"]:
            self.assertTrue(c["lint_ok"], f"Lint failed: {c.get('lint_violations')}")
            self.assertEqual(lint_svg(c["svg_inline"]), [])

    def test_stream_region_and_autopilot_and_deepen(self):
        fake = _FakeSwarmClient()
        reg_events = []
        reg = se.stream_region_swarm(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.2},
            has_user_ink=True,
            user_prompt="Compare the tradeoffs",
            emit=lambda n, p: reg_events.append((n, p)),
            client=fake,
        )
        self.assertEqual(reg["stats"]["total_agents"], 5)
        self.assertEqual(len(reg["cards"]), 2)
        self.assertTrue(any(n == "region_ink" for n, _ in reg_events))
        # Primary region rig streams a skeleton frame + per-item steps before its final card.
        main_id = next(c["card_id"] for c in reg["cards"] if not c["card_id"].startswith("region-cmp-"))
        frames = [p for n, p in reg_events if n == "rig_frame"]
        steps = [p for n, p in reg_events if n == "rig_step"]
        self.assertEqual(len(frames), 1)
        self.assertEqual(frames[0]["card_id"], main_id)
        self.assertEqual([s["step_index"] for s in steps], [0, 1, 2])
        for s in steps:
            self.assertEqual(s["card_id"], main_id)
            self.assertEqual(lint_svg(s["svg_inline"]), [])
        reg_names = [n for n, _ in reg_events]
        self.assertLess(reg_names.index("rig_frame"), reg_names.index("rig_step"))
        for c in reg["cards"]:
            self.assertTrue(c["lint_ok"])
            self.assertEqual(lint_svg(c["svg_inline"]), [])

        ap_events = []
        ap = se.stream_autopilot_step(
            image_b64="AAAA",
            goal="Explain equation 1",
            step_index=0,
            history=[],
            emit=lambda n, p: ap_events.append((n, p)),
            client=fake,
        )
        self.assertEqual(ap["stats"]["total_agents"], 3)
        self.assertTrue(any(n == "cu_action" for n, _ in ap_events))
        self.assertIsNotNone(ap["card"])

        deep = se.stream_deepen_swarm(
            term="FlashAttention",
            context="SRAM tiling",
            emit=lambda n, p: None,
            client=fake,
        )
        self.assertEqual(deep["stats"]["total_agents"], 3)
        self.assertEqual(len(deep["cards"]), 3)


class TestSpatialSlotPlacement(unittest.TestCase):
    def test_desktop_open_zone_preferred_over_ocr_dense_left(self):
        free_zones = [
            {"x": 0.02, "y": 0.10, "w": 0.26, "h": 0.70, "tier": "window_margin", "label": "Left sidebar"},
            {"x": 0.72, "y": 0.06, "w": 0.26, "h": 0.78, "tier": "desktop_open", "label": "Open wallpaper"},
        ]
        # Dense OCR text covers the left sidebar region.
        ocr_blocks = [
            {"id": f"o{i}", "text": "sidebar text", "x": 0.02, "y": 0.06 + i * 0.11, "w": 0.26, "h": 0.10}
            for i in range(6)
        ]
        # Target sits on the left/center, yet the slot should jump to open desktop space on the right.
        targets = [{"term": "Core", "x": 0.08, "y": 0.30, "w": 0.16, "h": 0.06}]
        slots = se.allocate_screen_slots(free_zones, targets, ocr_blocks=ocr_blocks)
        self.assertEqual(len(slots), 1)
        s = slots[0]
        self.assertGreaterEqual(s["x"], 0.72)
        self.assertLessEqual(s["x"] + s["w"], 0.98 + 1e-6)

    def test_allocate_screen_slots_avoids_ocr_blocks(self):
        # Neutral tier: only the OCR overlap penalty should steer the slot away from the text.
        free_zones = [{"x": 0.10, "y": 0.10, "w": 0.60, "h": 0.70}]
        ocr_blocks = [
            {"id": f"t{i}", "text": "text", "x": 0.08, "y": 0.05 + i * 0.13, "w": 0.30, "h": 0.14}
            for i in range(6)
        ]
        targets = [{"term": "A", "x": 0.15, "y": 0.30, "w": 0.15, "h": 0.06}]
        slots = se.allocate_screen_slots(free_zones, targets, ocr_blocks=ocr_blocks)
        self.assertEqual(len(slots), 1)
        s = slots[0]
        for b in ocr_blocks:
            self.assertFalse(se._rects_overlap(s, b, pad=0.012), (s, b))
        self.assertGreaterEqual(s["x"], 0.40)

    def test_multiple_objects_in_same_desktop_open_zone_never_overlap(self):
        free_zones = [{"x": 0.58, "y": 0.055, "w": 0.40, "h": 0.78, "tier": "desktop_open"}]
        targets = [
            {"term": "A", "x": 0.10, "y": 0.10, "w": 0.20, "h": 0.06},
            {"term": "B", "x": 0.10, "y": 0.40, "w": 0.20, "h": 0.06},
            {"term": "C", "x": 0.10, "y": 0.70, "w": 0.20, "h": 0.06},
        ]
        slots = se.allocate_screen_slots(free_zones, targets)
        self.assertEqual(len(slots), 3)
        in_zone = [
            s for s in slots
            if s["x"] >= 0.58 - 1e-6 and s["x"] + s["w"] <= 0.98 + 1e-6
        ]
        self.assertGreaterEqual(len(in_zone), 2)
        for s in in_zone:
            self.assertGreaterEqual(s["y"], 0.055 - 1e-6)
            self.assertLessEqual(s["y"] + s["h"], 0.84 + 1e-6)
        for i in range(len(slots)):
            for j in range(i + 1, len(slots)):
                self.assertFalse(se._rects_overlap(slots[i], slots[j], pad=0.0), (slots[i], slots[j]))


# ---------------------------------------------------------------------------
# Pure floating 3D object cutouts (render.pure_object_svg + object_svg_inline)
# ---------------------------------------------------------------------------

_SVG_NS = "{http://www.w3.org/2000/svg}"

# Plate / card chrome markers that must NEVER appear in a pure object cutout.
_CHROME_MARKERS = (
    '<rect x="0" y="0" width="400"',  # graph-paper plate rect
    '#E9E5DC',                        # plate grid path stroke
    'M6,14V6H14',                     # plate corner brackets
    'PLATE 0',                        # PLATE header text
    'ISO 2:1',                        # plate spec tag
    '#F6F4EF',                        # outer card canvas fill
)

_PURE_CASES = (
    ("MECHANISM", "mechanical", "Garbage Disposal", [
        ("Inlet", "Food enters the hopper."),
        ("Rotor", "Spinning plate flings scraps at 1725 rpm."),
        ("Stator", "Grind ring shreds particles."),
        ("Drain", "Water flushes slurry out."),
    ], None),
    ("CYCLE", "thermal", "Heat Pump", [
        ("Evaporator", "Absorbs heat from outside air."),
        ("Compressor", "Raises refrigerant pressure."),
        ("Condenser", "Releases heat indoors."),
        ("Expansion Valve", "Drops pressure & temperature."),
    ], {"modes": [{"name": "Heating", "summary": "a"}, {"name": "Cooling", "summary": "b"}]}),
    ("STATES", "bio", "Cell Cycle", [
        ("G1", "Cell grows."), ("S", "DNA replicates."), ("G2", "Prepares to divide."), ("M", "Mitosis."),
    ], {"gauges": [{"label": "DNA", "unit": "%", "values": [10, 50, 90, 100]}]}),
    ("WAVE", "wave", "Interference", [
        ("Source A", "Wave one."), ("Source B", "Phase-shifted wave."), ("Sum", "Superposition."),
    ], None),
    ("CIRCUIT", "electro", "Induction Cooktop", [
        ("Pan", "Steel target heats."), ("Field", "Alternating flux."), ("Coil", "Copper coil at 24 kHz."),
    ], None),
    ("STACK", "compute", "Network Stack", [
        ("Physical", "Bits."), ("Transport", "TCP."), ("Application", "HTTP & <html> 'quotes'."),
    ], None),
    ("FLOW", "compute", "FlashAttention", [
        ("Load Tile", "Fetch Q_i blocks to SRAM."), ("Softmax", "Online rescale."), ("Write", "Store O_i."),
    ], None),
    ("COMPARE", "general", "SRAM vs HBM", [
        ("SRAM", "Bandwidth is 19 TB/s on-chip."),
        ("HBM", "Bandwidth is 1.5 TB/s off-chip."),
    ], None),
)


class TestPureObjectSvg(unittest.TestCase):
    def _assert_pure(self, svg, kind=None, ctx=""):
        s = svg.decode("utf-8") if isinstance(svg, (bytes, bytearray)) else svg
        self.assertEqual(lint_svg(s), [], f"{ctx}: lint violations")
        root = ET.fromstring(s)
        self.assertEqual(root.tag, f"{_SVG_NS}svg")
        self.assertEqual(root.attrib.get("width"), "400")
        h = root.attrib.get("height")
        self.assertEqual(root.attrib.get("viewBox"), f"0 0 400 {h}")
        self.assertEqual(root.attrib.get("role"), "img")
        self.assertEqual(root.attrib.get("aria-labelledby"), "title desc")
        self.assertIn("data-theme", root.attrib)
        if kind is not None:
            self.assertEqual(root.attrib.get("data-kind"), kind)
        for marker in _CHROME_MARKERS:
            self.assertNotIn(marker, s, f"{ctx}: chrome marker {marker!r} leaked")
        # Transparent: no top-level background rect / path; no rect covers the full canvas.
        for child in root:
            self.assertNotIn(child.tag, (f"{_SVG_NS}rect", f"{_SVG_NS}path"), f"{ctx}: top-level backdrop")
        for rect in root.iter(f"{_SVG_NS}rect"):
            self.assertFalse(
                rect.attrib.get("width") == "400" and rect.attrib.get("height") == h,
                f"{ctx}: full-canvas backdrop rect",
            )
        # The 3D sculpture itself survives: 4-tone polygons + interactive callout pins.
        self.assertGreaterEqual(len(list(root.iter(f"{_SVG_NS}polygon"))), 3, ctx)
        self.assertTrue(any(True for _ in root.iterfind(f".//{_SVG_NS}g[@data-step]")), f"{ctx}: no data-step pins")
        return s

    def test_pure_object_svg_all_kinds_transparent_and_lint_clean(self):
        expected_rig = {
            "MECHANISM": "mechanism", "CYCLE": "thermal", "STATES": "states", "WAVE": "wave",
            "CIRCUIT": "circuit", "STACK": "stack", "FLOW": "stack", "COMPARE": "compare",
        }
        for kind, theme, term, fields, extra in _PURE_CASES:
            with self.subTest(kind=kind):
                meta = {"theme": theme, "subtitle": f"{term} subtitle", **(extra or {})}
                svg = render.pure_object_svg(kind, term, fields, meta=meta)
                self.assertIsInstance(svg, bytes)
                s = self._assert_pure(svg, kind=kind, ctx=kind)
                self.assertIn(f'data-rig="{expected_rig[kind]}"', s)

    def test_pure_object_svg_preserves_animated_parts_and_handles_odd_inputs(self):
        mech = render.pure_object_svg("MECHANISM", "M", [("a", "b")], {"theme": "mechanical"}).decode()
        self.assertIn('class="hc-spin"', mech)
        self.assertIn('class="hc-flow-line"', mech)
        states = render.pure_object_svg("STATES", "S", [("a", "b"), ("c", "d")], {"theme": "bio"}).decode()
        self.assertIn('class="hc-needle"', states)
        cmp_ = render.pure_object_svg("COMPARE", "C", [("A", "19 TB/s"), ("B", "1.5 TB/s")], {"theme": "general"}).decode()
        self.assertIn("19", cmp_)
        self.assertIn("VS", cmp_)

        # Rich dict items, empty skeleton, frozen-tuple meta, BRANCH, and escaping all stay lint-clean.
        dict_items = [{"label": "Load <Tile>", "body": "A & B", "icon": "chip", "stat": "19 TB/s"}] * 3
        self._assert_pure(render.pure_object_svg("FLOW", "Dicts", dict_items, {"theme": "compute"}), "FLOW", "dict")
        self._assert_pure(render.pure_object_svg("FLOW", "", [], None), "FLOW", "empty")
        self._assert_pure(render.pure_object_svg("CIRCUIT", "Frozen", (("a", "b"),), (("theme", "electro"),)), "CIRCUIT", "frozen")
        self._assert_pure(
            render.pure_object_svg("BRANCH", "Branch", [("If", "x > 0"), ("Yes", "40%"), ("No", "60%")], {"theme": "general"}),
            "BRANCH", "branch",
        )
        self._assert_pure(render.pure_object_svg("COMPARE", "One side", [("Only", "no numbers")], {}), "COMPARE", "cmp1")

    def test_svg_for_still_renders_full_plate_card(self):
        # pure_object_svg must not alter the classic card renderer.
        full = render.svg_for_uncached("MECHANISM", "Disposal", [("Inlet", "a"), ("Rotor", "b"), ("Drain", "c")], {"theme": "mechanical"})
        s = full.decode()
        self.assertIn("PLATE 01", s)
        self.assertIn('width="440"', s)
        self.assertEqual(lint_svg(s), [])


class _ThreeHeroClient(_FakeSwarmClient):
    """Quick scan flags all 3 objects as heroes (a wide, content-rich 4K screen)."""

    def chat_json(self, messages, response_format, max_tokens=450):
        res = super().chat_json(messages, response_format, max_tokens)
        if response_format["json_schema"]["name"] == "QuickObjects":
            for obj in res["data"]["objects"]:
                obj["hero"] = True
        return res


class TestObjectSvgInlineEvents(unittest.TestCase):
    def _check_obj(self, payload, ctx):
        self.assertIn("object_svg_inline", payload, ctx)
        obj = payload["object_svg_inline"]
        self.assertIn("<svg", obj, ctx)
        self.assertFalse(obj.startswith("<?xml"), ctx)
        self.assertEqual(lint_svg(obj), [], ctx)
        for marker in _CHROME_MARKERS:
            self.assertNotIn(marker, obj, f"{ctx}: {marker!r}")
        # svg_inline (classic card) is still shipped alongside it.
        self.assertIn("<svg", payload["svg_inline"], ctx)

    def test_object_svg_inline_on_rig_frame_rig_step_diagram_card(self):
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        se.stream_screen_swarm(emit=_emit, client=_FakeSwarmClient(), **_SCREEN_KW)
        counts = {"rig_frame": 0, "rig_step": 0, "diagram_card": 0}
        for name, payload in events:
            if name in counts:
                counts[name] += 1
                self._check_obj(payload, f"screen:{name}")
        self.assertEqual(counts, {"rig_frame": 2, "rig_step": 6, "diagram_card": 2})

        fake = _FakeSwarmClient()
        reg_events = []
        se.stream_region_swarm(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.2},
            has_user_ink=True,
            user_prompt="Compare the tradeoffs",
            emit=lambda n, p: reg_events.append((n, p)),
            client=fake,
        )
        deep_events = []
        se.stream_deepen_swarm(term="FlashAttention", context="SRAM", emit=lambda n, p: deep_events.append((n, p)), client=fake)
        ap_events = []
        se.stream_autopilot_step(
            image_b64="AAAA", goal="Explain", step_index=0, history=[],
            emit=lambda n, p: ap_events.append((n, p)), client=fake,
        )
        for label, evs, n_cards in (("region", reg_events, 2), ("deepen", deep_events, 3), ("autopilot", ap_events, 1)):
            seen = 0
            for name, payload in evs:
                if name in ("rig_frame", "rig_step", "diagram_card"):
                    self._check_obj(payload, f"{label}:{name}")
                if name == "diagram_card":
                    seen += 1
            self.assertEqual(seen, n_cards, label)
        self.assertTrue(any(n == "rig_frame" for n, _ in reg_events))
        self.assertTrue(any(n == "rig_step" for n, _ in reg_events))

    def test_screen_swarm_allows_three_hero_objects(self):
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=_ThreeHeroClient(), **_SCREEN_KW)
        self.assertEqual({c["object_id"] for c in out["cards"]}, {"obj-1", "obj-2", "obj-3"})
        # Quick scan + ink + pitfall + 3 heroes * (rig + critic) = 9 agents
        self.assertEqual(out["stats"]["total_agents"], 9)
        for c in out["cards"]:
            self._check_obj(c, f"hero:{c['object_id']}")

        capped = se.stream_screen_swarm(emit=lambda n, p: None, client=_ThreeHeroClient(), hero_limit=2, **_SCREEN_KW)
        self.assertEqual(len(capped["cards"]), 2)


class _FakeResp:
    def __init__(self, status, body=b"{}", headers=None):
        self.status = status
        self._body = body
        self.headers = headers or {}
        self.will_close = False

    def read(self):
        return self._body

    def close(self):
        pass


class _FakeConn:
    def __init__(self, actions):
        self.actions = actions
        self.calls = 0
        self.closed = False

    def request(self, *args, **kwargs):
        self.calls += 1

    def getresponse(self):
        action = self.actions[min(self.calls - 1, len(self.actions) - 1)]
        if isinstance(action, BaseException):
            raise action
        return action

    def close(self):
        self.closed = True


class TestClientReliability(unittest.TestCase):
    def test_timeout_not_retried(self):
        c = se.SwarmNexusClient(key="k")
        made = []

        def _new():
            conn = _FakeConn([TimeoutError("slow")])
            made.append(conn)
            return conn

        c._new_conn = _new
        with self.assertRaises(TimeoutError):
            c._post(b"{}")
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0].calls, 1)
        self.assertTrue(made[0].closed)

    def test_stale_pooled_conn_discarded_and_fresh_used(self):
        c = se.SwarmNexusClient(key="k")
        stale = _FakeConn([_FakeResp(200, b"stale")])
        stale._hc_t = time.monotonic() - 100.0
        c._pool.put_nowait(stale)
        fresh = _FakeConn([_FakeResp(200, b"fresh")])
        c._new_conn = lambda: fresh
        self.assertEqual(c._post(b"{}"), b"fresh")
        self.assertTrue(stale.closed)
        self.assertEqual(fresh.calls, 1)

    def test_retry_after_disconnected_uses_fresh_connection(self):
        c = se.SwarmNexusClient(key="k")
        stale = _FakeConn([ConnectionResetError("reset")])
        stale._hc_t = time.monotonic()
        c._pool.put_nowait(stale)
        fresh = _FakeConn([_FakeResp(200, b"ok")])
        c._new_conn = lambda: fresh
        self.assertEqual(c._post(b"{}"), b"ok")
        self.assertTrue(stale.closed)
        self.assertEqual(fresh.calls, 1)

    def test_429_retried_with_retry_after(self):
        c = se.SwarmNexusClient(key="k")
        made = []
        actions = [_FakeResp(429, b"slow down", {"Retry-After": "0"}), _FakeResp(200, b"ok")]

        def _new():
            conn = _FakeConn([actions[min(len(made), len(actions) - 1)]])
            made.append(conn)
            return conn

        c._new_conn = _new
        orig = se._retry_after_seconds
        se._retry_after_seconds = lambda headers, attempt=0: 0.0
        try:
            self.assertEqual(c._post(b"{}"), b"ok")
        finally:
            se._retry_after_seconds = orig
        self.assertEqual(len(made), 2)

    def test_chat_json_model_compliance_think_strip_and_finish_reason(self):
        c = se.SwarmNexusClient(key="k")
        captured = {}

        def _post(body):
            captured["body"] = json.loads(body)
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"content": "<think>x</think>{\"a\": 1}"}}],
                "model": "auto",
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            }).encode()

        c._post = _post
        res = c.chat_json([{"role": "user", "content": "hi"}], se.QUICK_OBJECTS_SCHEMA)
        self.assertEqual(res["data"], {"a": 1})
        self.assertEqual(captured["body"]["model"], "auto")
        self.assertEqual(captured["body"]["reasoning_effort"], "none")

        c._post = lambda body: json.dumps({
            "choices": [{"finish_reason": "length", "message": {"content": "{\"a\": 1"}}],
        }).encode()
        with self.assertRaises(ValueError):
            c.chat_json([{"role": "user", "content": "hi"}], se.QUICK_OBJECTS_SCHEMA)

    def test_rich_nexus_payload_and_gauge_mismatch_dropped(self):
        import rich_nexus as rn
        plan = {
            "kind": "STATES",
            "theme": "bio",
            "subtitle": "Three states",
            "items": [
                {"label": "A", "body": "a", "icon": "heart", "stat": "1"},
                {"label": "B", "body": "b", "icon": "heart", "stat": "2"},
                {"label": "C", "body": "c", "icon": "heart", "stat": "3"},
            ],
            "modes": None,
            "gauges": [
                {"label": "Ok", "unit": "%", "values": [10, 20, 30]},
                {"label": "Bad", "unit": "%", "values": [10, 20, 30, 40]},
            ],
        }
        out = rn.validate_rich_plan(plan)
        self.assertEqual([g["label"] for g in out["gauges"]], ["Ok"])
        self.assertEqual(out["modes"], [])

        client = rn.RichNexus("k")
        captured = {}

        def _post(body):
            captured["body"] = json.loads(body)
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"content": "<think>t</think>" + json.dumps(plan)}}],
                "model": "auto",
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            }).encode()

        client._post = _post
        res = client.plan_topic("term", "excerpt")
        self.assertTrue(res["ok"])
        self.assertEqual(captured["body"]["model"], "auto")
        self.assertEqual(captured["body"]["reasoning_effort"], "none")

    def test_doe_nexus_cache_branch_and_unknown_kind(self):
        import doe_nexus as dn
        with self.assertRaises(ValueError):
            dn.validate({"kind": "NOPE", "items": []}, None)
        client = dn.Nexus("k")
        captured = {}

        def _post(body):
            captured["body"] = json.loads(body)
            content = json.dumps({"h": "Return cached value.", "m": "Fetch DB, store, return."})
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"content": "<think>x</think>" + content}}],
                "model": "auto",
            }).encode()

        client._post = _post
        kind, fields, model = client.lookup(
            "cache boolean", "When does Boolean A && B run? cache hit returns cached; on a miss compute."
        )
        self.assertEqual(kind, "BRANCH")
        self.assertEqual(captured["body"]["model"], "auto")
        self.assertEqual(captured["body"]["reasoning_effort"], "none")
        self.assertIn("CACHE_BRANCH", captured["body"]["messages"][1]["content"])


class TestReviewFixes(unittest.TestCase):
    def test_fuse_targets_skips_ungrounded_and_clamps_bad_coords(self):
        vision = [{"term": "FlashAttention SRAM Tiling", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.2,
                   "excerpt": "e", "why": "w"}]
        concepts = [{"term": "FlashAttention SRAM Tiling", "ocr_ids": ["missing"], "excerpt": "e", "why": "w"}]
        blocks = [{"id": "o1", "text": "x", "x": 0.2, "y": 0.2, "w": 0.2, "h": 0.04}]
        fused = se.fuse_targets(vision, concepts, blocks, max_cards=4)
        self.assertEqual(len(fused), 1)
        self.assertEqual(fused[0]["source"], "vision")
        self.assertAlmostEqual(fused[0]["x"], 0.1, places=3)

        bad_blocks = [{"id": "o1", "text": "t", "x": None, "y": None, "w": None, "h": None}]
        bad_concepts = [{"term": "Null coords", "ocr_ids": ["o1"], "excerpt": "e", "why": "w"}]
        fused2 = se.fuse_targets([], bad_concepts, bad_blocks, max_cards=4)
        self.assertEqual(len(fused2), 1)
        self.assertGreaterEqual(fused2[0]["x"], 0.0)
        self.assertLessEqual(fused2[0]["x"] + fused2[0]["w"], 1.0001)

        far_blocks = [
            {"id": "o1", "text": "a", "x": 0.0, "y": 0.0, "w": 0.2, "h": 0.05},
            {"id": "o2", "text": "b", "x": 0.8, "y": 0.9, "w": 0.2, "h": 0.05},
        ]
        far_concepts = [{"term": "Far apart", "ocr_ids": ["o1", "o2"], "excerpt": "e", "why": "w"}]
        fused3 = se.fuse_targets([], far_concepts, far_blocks, max_cards=4)
        self.assertEqual(len(fused3), 1)
        self.assertLessEqual(fused3[0]["w"] * fused3[0]["h"], 0.25)

    def test_fuse_targets_caps_before_sort(self):
        blocks = [
            {"id": "o1", "text": "a", "x": 0.2, "y": 0.8, "w": 0.2, "h": 0.04},
            {"id": "o2", "text": "b", "x": 0.2, "y": 0.85, "w": 0.2, "h": 0.04},
        ]
        concepts = [
            {"term": "Grounded Alpha", "ocr_ids": ["o1"], "excerpt": "e", "why": "w"},
            {"term": "Grounded Beta", "ocr_ids": ["o2"], "excerpt": "e", "why": "w"},
        ]
        vision = [
            {"term": "Vision Gamma", "x": 0.1, "y": 0.05, "w": 0.2, "h": 0.05, "excerpt": "e", "why": "w"},
            {"term": "Vision Delta", "x": 0.1, "y": 0.12, "w": 0.2, "h": 0.05, "excerpt": "e", "why": "w"},
        ]
        fused = se.fuse_targets(vision, concepts, blocks, max_cards=2)
        self.assertEqual({t["term"] for t in fused}, {"Grounded Alpha", "Grounded Beta"})

    def test_five_slots_without_zones_do_not_overlap(self):
        targets = [
            {"term": f"T{i}", "x": 0.3, "y": 0.1 + i * 0.15, "w": 0.2, "h": 0.05}
            for i in range(5)
        ]
        slots = se.allocate_screen_slots([], targets)
        self.assertEqual(len(slots), 5)
        for i in range(len(slots)):
            for j in range(i + 1, len(slots)):
                self.assertFalse(se._rects_overlap(slots[i], slots[j], pad=0.0), (slots[i], slots[j]))

    def test_snapshot_store_returns_copy(self):
        store = se.SnapshotStore()
        sid = store.put("abc", ocr_blocks=[{"id": "o1"}])
        snap = store.get(sid)
        snap["image_b64"] = "mutated"
        snap["ocr_blocks"].append({"id": "o2"})
        again = store.get(sid)
        self.assertEqual(again["image_b64"], "abc")
        self.assertEqual(len(again["ocr_blocks"]), 1)

    def test_coordinate_scale_and_none_defaults(self):
        obj = se.validate_quick_object(
            {"term": "Pixel", "x": 240, "y": 220, "w": 420, "h": 140, "color": "amber", "style": "bracket"}
        )
        self.assertAlmostEqual(obj["anchor_rect"]["x"], 0.24, places=2)
        self.assertAlmostEqual(obj["anchor_rect"]["y"], 0.22, places=2)
        obj2 = se.validate_quick_object({"term": "Null", "x": None, "y": None})
        self.assertAlmostEqual(obj2["anchor_rect"]["x"], 0.3, places=2)
        self.assertAlmostEqual(obj2["anchor_rect"]["y"], 0.3, places=2)

    def test_critic_enrichment_always_after_card(self):
        class _CriticFirstClient(_FakeSwarmClient):
            def chat_json(self, messages, response_format, max_tokens=450):
                name = response_format["json_schema"]["name"]
                if name == "RichDiagramPlan":
                    time.sleep(0.15)
                return super().chat_json(messages, response_format, max_tokens)

        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=_CriticFirstClient(), **_SCREEN_KW)
        self.assertEqual(events[-1][0], "swarm_done")
        for card in out["cards"]:
            cid = card["card_id"]
            card_idx = next(i for i, (n, p) in enumerate(events) if n == "diagram_card" and p["card_id"] == cid)
            enr_idx = next(i for i, (n, p) in enumerate(events) if n == "card_enrichment" and p["card_id"] == cid)
            self.assertLess(card_idx, enr_idx)

    def test_one_rig_failure_does_not_abort_swarm(self):
        class _OneRigFailsClient(_ThreeHeroClient):
            def __init__(self):
                super().__init__()
                self.failed_once = False

            def chat_json(self, messages, response_format, max_tokens=450):
                if response_format["json_schema"]["name"] == "RichDiagramPlan":
                    with self._lock:
                        fail = not self.failed_once
                        self.failed_once = True
                    if fail:
                        raise RuntimeError("boom")
                return super().chat_json(messages, response_format, max_tokens)

        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=_OneRigFailsClient(), **_SCREEN_KW)
        self.assertEqual(events[-1][0], "swarm_done")
        self.assertEqual(len(out["cards"]), 2)
        failed_cards = [p["card_id"] for n, p in events if n == "diagram_card"]
        enriched = [p["card_id"] for n, p in events if n == "card_enrichment"]
        self.assertTrue(set(enriched).issubset(set(failed_cards)))
        self.assertGreaterEqual(out["stats"]["failed_agents"], 1)

    def test_no_image_skips_vision_scout(self):
        fake = _LegacyFakeClient()
        events = []
        out = se.stream_screen_swarm(
            emit=lambda n, p: events.append((n, p)),
            client=fake,
            image_b64="",
            ocr_blocks=_SCREEN_KW["ocr_blocks"],
            free_zones=[],
            max_cards=4,
        )
        self.assertEqual(events[-1][0], "swarm_done")
        self.assertNotIn("ScreenVisionMap", fake.calls)
        self.assertIn("OcrConceptSelection", fake.calls)
        self.assertEqual(len(out["cards"]), 1)

    def test_region_companion_slot_never_overlaps_main(self):
        events = []
        se.stream_region_swarm(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.5, "w": 0.3, "h": 0.2},
            has_user_ink=False,
            user_prompt="Compare the tradeoffs",
            emit=lambda n, p: events.append((n, p)),
            client=_FakeSwarmClient(),
        )
        slots = [p["slot"] for n, p in events if n == "diagram_card"]
        self.assertEqual(len(slots), 2)
        self.assertFalse(se._rects_overlap(slots[0], slots[1], pad=0.0), slots)

    def test_autopilot_nav_fallback_and_scroll_sign(self):
        class _NavFailsClient(_FakeSwarmClient):
            def chat_json(self, messages, response_format, max_tokens=450):
                if response_format["json_schema"]["name"] == "ComputerUseActionPlan":
                    raise RuntimeError("nav down")
                return super().chat_json(messages, response_format, max_tokens)

        events = []
        out = se.stream_autopilot_step(
            image_b64="AAAA", goal="Explain", step_index=0, history=[],
            emit=lambda n, p: events.append((n, p)), client=_NavFailsClient(),
        )
        cu = [p for n, p in events if n == "cu_action"]
        self.assertEqual(len(cu), 1)
        self.assertTrue(cu[0].get("fallback"))
        self.assertEqual(cu[0]["step_index"], 0)
        self.assertEqual(events[-1][0], "swarm_done")
        self.assertIsNotNone(out)

        class _ScrollClient(_FakeSwarmClient):
            def chat_json(self, messages, response_format, max_tokens=450):
                res = super().chat_json(messages, response_format, max_tokens)
                if response_format["json_schema"]["name"] == "ComputerUseActionPlan":
                    res["data"]["action"] = "scroll_down"
                    res["data"]["scroll_dy"] = 6
                return res

        ap_events = []
        out2 = se.stream_autopilot_step(
            image_b64="AAAA", goal="Explain", step_index=1, history=[],
            emit=lambda n, p: ap_events.append((n, p)), client=_ScrollClient(),
        )
        self.assertEqual(out2["action"]["scroll_dy"], -6)

    def test_build_swarm_closes_client_on_failure(self):
        import nexus_build_swarm as nbs

        class _BoomClient:
            last = None

            def __init__(self, *args, **kwargs):
                self.closed = False
                _BoomClient.last = self

            def prewarm(self, n):
                raise RuntimeError("prewarm boom")

            def close(self):
                self.closed = True

        orig = nbs.SwarmNexusClient
        nbs.SwarmNexusClient = _BoomClient
        try:
            with self.assertRaises(RuntimeError):
                nbs.run_build_swarm()
        finally:
            nbs.SwarmNexusClient = orig
        self.assertTrue(_BoomClient.last.closed)

    def test_build_swarm_offline_report_written(self):
        import nexus_build_swarm as nbs

        class _FakeBuildClient:
            def __init__(self, *args, **kwargs):
                self.closed = False

            def prewarm(self, n):
                return 0

            def close(self):
                self.closed = True

            def chat_json(self, messages, response_format, max_tokens=450):
                name = response_format["json_schema"]["name"]
                if name == "AuditFindingList":
                    data = {"file": "x", "overall_score": 7, "findings": []}
                elif name == "JudgeCritique":
                    data = {"axis": "a", "score_10": 8, "strength": "s", "gap_or_limit": "g", "actionable_tip": "t"}
                else:
                    data = {
                        "kind": "FLOW", "theme": "compute", "subtitle": "Three steps",
                        "items": [
                            {"label": "A", "body": "a", "icon": "chip", "stat": "1"},
                            {"label": "B", "body": "b", "icon": "chip", "stat": "2"},
                            {"label": "C", "body": "c", "icon": "chip", "stat": "3"},
                        ],
                        "modes": [], "gauges": [],
                    }
                return {
                    "data": data, "model": "auto", "elapsed_ms": 5.0,
                    "prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2, "tok_per_s": 1.0,
                }

        orig_client = nbs.SwarmNexusClient
        orig_cap = nbs.capture_local_macos_screen
        orig_root = nbs.ROOT
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as td:
            nbs.SwarmNexusClient = _FakeBuildClient
            nbs.capture_local_macos_screen = lambda **k: (_ for _ in ()).throw(RuntimeError("no screen"))
            nbs.ROOT = Path(td)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    report = nbs.run_build_swarm()
            finally:
                nbs.SwarmNexusClient = orig_client
                nbs.capture_local_macos_screen = orig_cap
                nbs.ROOT = orig_root
            out = Path(td) / "swarm_eval_report.json"
            self.assertTrue(out.is_file())
            self.assertFalse((Path(td) / "swarm_eval_report.json.tmp").exists())
            self.assertEqual(report["wave_b"]["scenarios_ok"], len(nbs.STRESS_SCENARIOS))
            self.assertFalse(report["wave_b"]["live_screen_vision"]["ok"])


class TestRichPlanIntentFields(unittest.TestCase):
    def _base(self, **over):
        plan = {
            "kind": "FLOW",
            "theme": "general",
            "subtitle": "Three steps",
            "items": [
                {"label": "A", "body": "a", "icon": "spark", "stat": "1"},
                {"label": "B", "body": "b", "icon": "spark", "stat": "2"},
                {"label": "C", "body": "c", "icon": "spark", "stat": "3"},
            ],
            "modes": [],
            "gauges": [],
        }
        plan.update(over)
        return plan

    def test_schema_and_kinds_aligned_with_renderer(self):
        import rich_nexus as rn
        self.assertTrue({"WAVE", "CIRCUIT", "STACK", "CURVE"} <= set(rn.KINDS))
        self.assertTrue(set(rn.KINDS) <= set(render._KIND_BADGE))
        schema = rn.RESPONSE_FORMAT["json_schema"]["schema"]
        self.assertFalse(schema["additionalProperties"])
        for field in ("why_here", "hero_step"):
            self.assertIn(field, schema["required"])
            self.assertIn(field, schema["properties"])
        self.assertEqual(schema["properties"]["hero_step"]["type"], "integer")
        for kind in ("WAVE", "CIRCUIT", "STACK", "CURVE"):
            self.assertIn(kind, schema["properties"]["kind"]["enum"])
            out = rn.validate_rich_plan(self._base(kind=kind))
            self.assertEqual(out["kind"], kind)
            svg = render.svg_for_uncached(kind, "Wave", out["items"], meta=out["meta"]).decode()
            self.assertIn(f'data-kind="{kind}"', svg)
            self.assertEqual(lint_svg(svg), [], kind)

    def test_curve_kind_plots_and_lints(self):
        import render as r
        items = [
            {"label": "Read the signed area", "body": "The definite integral sums the signed area between the curve and the x-axis.", "icon": "curve", "stat": "area from a to b"},
            {"label": "Find an antiderivative", "body": "For x² the antiderivative is x³/3.", "icon": "sigma", "stat": "F(x) = x³/3"},
            {"label": "Apply the theorem", "body": "The integral equals F(b) − F(a).", "icon": "bolt", "stat": "F(3) − F(0)"},
            {"label": "Evaluate x² from 0 to 3", "body": "Substituting gives 27/3 − 0 = 9.", "icon": "check", "stat": "= 9"},
        ]
        for term, want in (("Integrals", "area"), ("Deadweight Loss", "crossing")):
            meta = {"theme": "general", "hero_step": 2}
            card = r.svg_for_uncached("CURVE", term, items, meta=meta).decode()
            pure = r.pure_object_svg("CURVE", term, items, meta=meta).decode()
            self.assertEqual(lint_svg(card), [], term)
            self.assertEqual(lint_svg(pure), [], term)
            self.assertIn('class="hc-curve-line"', card)
            self.assertIn('class="hc-area-fill"', card)
            self.assertIn('data-rig="curve"', pure)
            self.assertIn('data-plate="PLATE 07 · CURVE BOARD"', card)
        self.assertEqual(r._curve_shape("Integrals", [("area", "under curve")]), "area")
        self.assertEqual(r._curve_shape("Deadweight Loss", [("ceiling", "supply and demand")]), "crossing")
        self.assertEqual(r._curve_readout([("Evaluate", "27/3 − 0 = 9")], ["= 9"], "area"), "∫ f(x) dx = 9")

    def test_validate_why_here_and_hero_step_sanitize(self):
        import rich_nexus as rn
        out = rn.validate_rich_plan(self._base())
        self.assertEqual(out["why_here"], "")
        self.assertEqual(out["hero_step"], 0)
        self.assertEqual(out["meta"]["why_here"], "")
        self.assertEqual(out["meta"]["hero_step"], 0)

        long = "  heat   moves through a closed loop not a flame and never a fire at all  "
        out = rn.validate_rich_plan(self._base(why_here=long, hero_step=2))
        self.assertLessEqual(len(out["why_here"]), 68)
        self.assertTrue(out["why_here"].startswith("heat moves through a closed loop"))
        self.assertNotIn("  ", out["why_here"])
        self.assertEqual(out["hero_step"], 2)
        self.assertEqual(out["meta"]["why_here"], out["why_here"])
        self.assertEqual(out["meta"]["hero_step"], 2)

        self.assertEqual(rn.validate_rich_plan(self._base(hero_step=99))["hero_step"], 2)
        self.assertEqual(rn.validate_rich_plan(self._base(hero_step=-4))["hero_step"], 0)
        for bad in ("2", None, True, [], {}, 1.5, 1.0, "abc"):
            self.assertEqual(rn.validate_rich_plan(self._base(hero_step=bad))["hero_step"], 0, repr(bad))
        self.assertEqual(rn.validate_rich_plan(self._base(why_here=123))["why_here"], "")

    def test_plan_topic_returns_why_here_and_hero_step(self):
        import rich_nexus as rn
        plan = self._base(kind="CYCLE", theme="thermal", why_here="heat moves in a loop", hero_step=1)
        client = rn.RichNexus("k")
        captured = {}

        def _post(body):
            captured["body"] = json.loads(body)
            return json.dumps({
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(plan)}}],
                "model": "auto",
                "usage": {"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3},
            }).encode()

        client._post = _post
        res = client.plan_topic("Heat pump", "excerpt")
        self.assertEqual(res["why_here"], "heat moves in a loop")
        self.assertEqual(res["hero_step"], 1)
        self.assertEqual(res["meta"]["hero_step"], 1)
        sent_schema = captured["body"]["response_format"]["json_schema"]["schema"]
        self.assertIn("why_here", sent_schema["required"])
        self.assertIn("hero_step", sent_schema["required"])


class _WhyHeroClient(_FakeSwarmClient):
    def chat_json(self, messages, response_format, max_tokens=450):
        res = super().chat_json(messages, response_format, max_tokens)
        if response_format["json_schema"]["name"] == "RichDiagramPlan":
            res["data"]["why_here"] = "Tile in SRAM, not HBM"
            res["data"]["hero_step"] = 1
        return res


class TestSwarmWhyHeroPassthrough(unittest.TestCase):
    def test_rig_and_card_payloads_carry_why_here_and_hero_step(self):
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=_WhyHeroClient(), **_SCREEN_KW)
        self.assertEqual(len(out["cards"]), 2)
        for card in out["cards"]:
            self.assertEqual(card["why_here"], "Tile in SRAM, not HBM")
            self.assertEqual(card["hero_step"], 1)
            self.assertEqual(card["meta"]["why_here"], "Tile in SRAM, not HBM")
            self.assertEqual(card["meta"]["hero_step"], 1)
        frames = [p for n, p in events if n == "rig_frame"]
        self.assertTrue(frames)
        for p in frames:
            self.assertIn("why_here", p)
            self.assertIn("hero_step", p)
        steps = [p for n, p in events if n == "rig_step"]
        self.assertTrue(steps)
        for p in steps:
            self.assertIn("hero_step", p)

    def test_vision_why_not_overwritten_by_quick_explain(self):
        obj = se.validate_quick_object({
            "term": "T",
            "why": "Vision planner rationale",
            "quick_explain": "Quick sentence",
        })
        self.assertEqual(obj["why"], "Vision planner rationale")
        self.assertEqual(obj["quick_explain"], "Quick sentence")

        class _WhyQuickClient(_FakeSwarmClient):
            def chat_json(self, messages, response_format, max_tokens=450):
                res = super().chat_json(messages, response_format, max_tokens)
                if response_format["json_schema"]["name"] == "QuickObjects":
                    res["data"]["objects"][0]["why"] = "Vision planner rationale"
                return res

        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        se.stream_screen_swarm(emit=_emit, client=_WhyQuickClient(), **_SCREEN_KW)
        plan_ready = next(p for n, p in events if n == "plan_ready")
        self.assertEqual(plan_ready["targets"][0]["why"], "Vision planner rationale")


class TestMetaArtifactGuard(unittest.TestCase):
    def test_is_meta_text_flags_meta_artifacts(self):
        for s in [
            "Cropped text fragment",
            "Transformer paper excerpt (cropped)",
            "Prose, not equation",
            "Correct model vs Pitfall",
            "Model comparison",
            "Tradeoff callout",
            "Cropped prose: Text is cut at both edges, leaving partial words.",
            "Layered diagram: Stacked layers with numbered annotations for encoder mentions.",
            "Correct mental model",
            "Common pitfall",
            "Evidence in the excerpt",
            "Tradeoff to keep in view",
            "Pitfalls & Tradeoffs",
            "Dark-background prose is cut off at both edges, leaving partial words like 'connect' and 'mach'.",
            "Transformer text excerpt",
            "Attention is not cropping.",
            "Selected Region",
        ]:
            self.assertTrue(se._is_meta_text(s), s)

    def test_is_meta_text_allows_real_concepts(self):
        for s in [
            "Scaled Dot-Product Attention",
            "Encoder stack",
            "Heat pump",
            "Eddy currents in pan",
            "Transformer architecture",
            "Self-attention",
            "Multi-head attention",
            "Layer normalization",
            "Residual connection",
            "FlashAttention computes exact softmax attention, not a low-rank approximation.",
            "Dividing by sqrt(d_k) keeps softmax gradients stable.",
            "Rescales previous output accumulator whenever a new block max is found.",
        ]:
            self.assertFalse(se._is_meta_text(s), s)

    def test_validate_quick_object_drops_meta_objects(self):
        self.assertIsNone(se.validate_quick_object(
            {"term": "Cropped text fragment", "tag": "Cropped", "quick_explain": "Partial words."}
        ))
        self.assertIsNone(se.validate_quick_object(
            {"term": "Transformer text excerpt", "tag": "Excerpt", "quick_explain": "Something."}
        ))
        self.assertIsNone(se.validate_quick_object(
            {"term": "Attention", "tag": "Cropped text", "quick_explain": "Something."}
        ))
        self.assertIsNone(se.validate_quick_object(
            {"term": "Attention", "tag": "Core",
             "quick_explain": "Dark-background prose is cut off at both edges, leaving partial words."}
        ))
        ok = se.validate_quick_object({
            "term": "Scaled Dot-Product Attention",
            "tag": "Attention core",
            "quick_explain": "Attention weights each value by query-key similarity.",
        })
        self.assertIsNotNone(ok)
        self.assertEqual(ok["term"], "Scaled Dot-Product Attention")

    def test_fuse_targets_drops_meta_targets_and_dedupes(self):
        blocks = [{"id": "o1", "text": "Transformer", "x": 0.2, "y": 0.2, "w": 0.2, "h": 0.04}]
        concepts = [
            {"term": "Transformer paper excerpt (cropped)", "ocr_ids": ["o1"],
             "excerpt": "Cropped prose", "why": "w"},
            {"term": "Transformer architecture", "ocr_ids": ["o1"],
             "excerpt": "Encoder-decoder with self-attention.", "why": "w"},
        ]
        vision = [
            {"term": "Prose, not equation", "x": 0.1, "y": 0.1, "w": 0.2, "h": 0.05,
             "excerpt": "x", "why": "w"},
            {"term": "Self-Attention", "x": 0.1, "y": 0.3, "w": 0.2, "h": 0.05,
             "excerpt": "x", "why": "w"},
            {"term": "Self-Attention", "x": 0.1, "y": 0.4, "w": 0.2, "h": 0.05,
             "excerpt": "x", "why": "w"},
        ]
        fused = se.fuse_targets(vision, concepts, blocks, max_cards=4)
        self.assertEqual([t["term"] for t in fused], ["Transformer architecture", "Self-Attention"])

    def test_validators_drop_meta_targets_insights_and_enrichment(self):
        vmap = se.validate_vision_map({
            "app_context": "PDF", "summary": "s", "free_zones": [],
            "targets": [
                {"term": "Transformer paper excerpt (cropped)", "x": 0.1, "y": 0.1,
                 "w": 0.2, "h": 0.05, "excerpt": "x", "why": "w"},
                {"term": "Scaled Dot-Product Attention", "x": 0.1, "y": 0.2,
                 "w": 0.2, "h": 0.05, "excerpt": "softmax(QK^T/sqrt(d_k))V", "why": "core"},
            ],
        })
        self.assertEqual([t["term"] for t in vmap["targets"]], ["Scaled Dot-Product Attention"])

        insights = se.validate_pitfall_plan({"insights": [
            {"title": "Cropped prose", "insight": "Text is cut off at both edges.",
             "x": 0.5, "y": 0.5, "severity": "gotcha", "followups": ["a"]},
            {"title": "Scaling matters", "insight": "Dividing by sqrt(d_k) keeps softmax gradients stable.",
             "x": 0.5, "y": 0.5, "severity": "key", "followups": ["b"]},
        ]})
        self.assertEqual([i["title"] for i in insights], ["Scaling matters"])

        enr = se.validate_card_enrichment({
            "takeaway": "Cropped prose hides meaning.",
            "misconception_check": "Attention is not cropping.",
            "drill_prompts": ["What is attention?", "Why sqrt(d_k)?"],
        })
        self.assertEqual(enr["takeaway"], "")
        self.assertEqual(enr["misconception_check"], "")
        self.assertEqual(enr["drill_prompts"], ["What is attention?", "Why sqrt(d_k)?"])

    def test_wants_companion_keywords(self):
        for p in [
            "Compare these", "self-attention vs RNN", "tradeoffs?", "What are the pitfalls",
            "common mistake", "misconception about attention", "difference between encoder and decoder",
        ]:
            self.assertTrue(se._wants_companion(p), p)
        for p in ["", "Explain this", "What does this mean?", "summarize the paragraph", "how does attention work"]:
            self.assertFalse(se._wants_companion(p), p)

    def test_derive_concept_term(self):
        self.assertEqual(
            se._derive_concept_term("Explain the Transformer architecture"),
            "Transformer architecture",
        )
        self.assertEqual(
            se._extract_concept_phrase("Scaled Dot-Product Attention computes softmax(QK^T/sqrt(d_k))V."),
            "Scaled dot-product attention",
        )
        self.assertIsNone(se._derive_concept_term("", ("Cropped prose: partial words at both edges.",)))
        self.assertEqual(
            se._derive_concept_term("", ("Cropped text fragment. Transformer attention links encoder and decoder.",)),
            "Transformer architecture",
        )


class _MetaRegionClient(_FakeSwarmClient):
    """Reproduces the live /swarm failure: meta term, meta pins, meta enrichment."""

    def __init__(self, term="Transformer paper excerpt (cropped)",
                 extracted="Scaled Dot-Product Attention computes softmax(QK^T/sqrt(d_k))V.",
                 seed="Attention weights each value by its query-key similarity."):
        super().__init__()
        self._region_vision = {
            "term": term,
            "extracted_content": extracted,
            "app_context": "PDF page",
            "explanation_seed": seed,
            "user_ink_intent": "User circled the attention equation",
        }

    def chat_json(self, messages, response_format, max_tokens=450):
        res = super().chat_json(messages, response_format, max_tokens)
        name = response_format["json_schema"]["name"]
        if name == "RegionVisionPlan":
            res["data"] = dict(self._region_vision)
        elif name == "RegionInkPlan":
            res["data"] = {"pins": [
                {"label": "Model comparison", "note": "Two options side by side", "x": 0.2, "y": 0.2, "color": "amber"},
                {"label": "Tradeoff callout", "note": "Keep in view", "x": 0.4, "y": 0.2, "color": "amber"},
                {"label": "Cropped prose", "note": "Text is cut at both edges, leaving partial words.",
                 "x": 0.5, "y": 0.4, "color": "cobalt"},
                {"label": "Layered diagram",
                 "note": "Stacked layers with numbered annotations for encoder mentions.",
                 "x": 0.6, "y": 0.5, "color": "cobalt"},
                {"label": "Attention core", "note": "Scaled dot-product attention over queries and keys.",
                 "x": 0.3, "y": 0.6, "color": "amber"},
                {"label": "Encoder stack", "note": "Identical layers of self-attention and feed-forward.",
                 "x": 0.4, "y": 0.7, "color": "teal"},
                {"label": "Decoder stack", "note": "Masked self-attention over prior outputs.",
                 "x": 0.5, "y": 0.8, "color": "teal"},
            ]}
        elif name == "CardEnrichment":
            res["data"] = {
                "takeaway": "Dark-background prose is cut off at both edges, leaving partial words.",
                "misconception_check": "Cropped text hides meaning.",
                "drill_prompts": ["What is attention?", "Why scale by sqrt(d_k)?"],
            }
        return res


class TestRegionAndScreenSanitization(unittest.TestCase):
    def test_region_sanitization_drops_meta_term_pins_and_enrichment(self):
        events = []
        out = se.stream_region_swarm(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.2},
            has_user_ink=True,
            emit=lambda n, p: events.append((n, p)),
            client=_MetaRegionClient(),
        )
        self.assertEqual(len(out["cards"]), 1)  # companion is OFF by default
        main = out["cards"][0]
        self.assertEqual(main["term"], "Scaled dot-product attention")
        self.assertFalse(se._is_meta_text(main["term"]))
        self.assertEqual(main["why"], "User circled the attention equation")
        pins = next(p for n, p in events if n == "region_ink")["pins"]
        self.assertEqual([p["label"] for p in pins], ["Attention core", "Encoder stack", "Decoder stack"])
        for p in pins:
            self.assertFalse(se._is_meta_text(p["label"]))
            self.assertFalse(se._is_meta_text(p["note"]))
        enr = next(p for n, p in events if n == "card_enrichment")
        self.assertEqual(enr["takeaway"], "")
        self.assertEqual(enr["misconception_check"], "")
        self.assertEqual(enr["drill_prompts"], ["What is attention?", "Why scale by sqrt(d_k)?"])

    def test_region_derives_term_from_prompt_when_content_is_meta(self):
        events = []
        out = se.stream_region_swarm(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.2},
            user_prompt="Explain the Transformer architecture",
            emit=lambda n, p: events.append((n, p)),
            client=_MetaRegionClient(
                term="Transformer paper excerpt (cropped)",
                extracted="Cropped prose: Text is cut at both edges, leaving partial words.",
                seed="Dark-background prose is cut off at both edges.",
            ),
        )
        self.assertEqual(len(out["cards"]), 1)
        self.assertEqual(out["cards"][0]["term"], "Transformer architecture")
        # No companion unless asked; the prompt here is not a tradeoff request.
        self.assertFalse(any(c["card_id"].startswith("region-cmp-") for c in out["cards"]))

    def test_region_emits_no_diagram_when_no_clean_concept_can_be_derived(self):
        events = []
        out = se.stream_region_swarm(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.2},
            emit=lambda n, p: events.append((n, p)),
            client=_MetaRegionClient(
                term="Transformer paper excerpt (cropped)",
                extracted="Cropped prose: Text is cut at both edges, leaving partial words.",
                seed="Dark-background prose is cut off at both edges, leaving partial words.",
            ),
        )
        self.assertEqual(out["cards"], [])
        self.assertFalse(any(n == "diagram_card" for n, _ in events))
        self.assertFalse(any(n == "rig_frame" for n, _ in events))

    def test_region_companion_default_off_and_on_demand(self):
        kw = dict(
            crop_b64="AAAA",
            crop_rect={"x": 0.2, "y": 0.3, "w": 0.3, "h": 0.2},
            has_user_ink=False,
            client=_FakeSwarmClient(),
        )
        off_events = []
        off = se.stream_region_swarm(emit=lambda n, p: off_events.append((n, p)), **kw)
        self.assertEqual(len(off["cards"]), 1)
        self.assertEqual(off["stats"]["total_agents"], 4)
        self.assertFalse(any(
            n == "diagram_card" and p.get("card_id", "").startswith("region-cmp-")
            for n, p in off_events
        ))

        on_events = []
        on = se.stream_region_swarm(
            user_prompt="What are the tradeoffs?", emit=lambda n, p: on_events.append((n, p)), **kw
        )
        self.assertEqual(len(on["cards"]), 2)
        self.assertEqual(on["stats"]["total_agents"], 5)
        comp = next(c for c in on["cards"] if c["card_id"].startswith("region-cmp-"))
        self.assertIn("Online Softmax Update", comp["term"])
        self.assertFalse(se._is_meta_text(comp["term"]))
        self.assertNotIn("Pitfalls", comp["term"])


class _MetaQuickClient(_FakeSwarmClient):
    def chat_json(self, messages, response_format, max_tokens=450):
        res = super().chat_json(messages, response_format, max_tokens)
        if response_format["json_schema"]["name"] == "QuickObjects":
            res["data"]["objects"] = [
                {
                    "term": "Transformer text excerpt",
                    "x": 0.1, "y": 0.1, "w": 0.4, "h": 0.2,
                    "tag": "Cropped text fragment",
                    "quick_explain": "Dark-background prose is cut off at both edges, leaving partial words.",
                    "metric": "", "color": "amber", "style": "bracket", "hero": True,
                    "excerpt": "Cropped prose with partial words.",
                },
                {
                    "term": "Scaled Dot-Product Attention",
                    "x": 0.1, "y": 0.4, "w": 0.4, "h": 0.1,
                    "tag": "Attention core",
                    "quick_explain": "Attention weights each value by query-key similarity.",
                    "metric": "1/sqrt(d_k)", "color": "amber", "style": "bracket", "hero": True,
                    "excerpt": "softmax(QK^T/sqrt(d_k))V",
                },
                {
                    "term": "Encoder Stack",
                    "x": 0.1, "y": 0.6, "w": 0.3, "h": 0.1,
                    "tag": "Layers",
                    "quick_explain": "Six identical layers refine token representations.",
                    "metric": "N=6", "color": "cobalt", "style": "halo", "hero": False,
                    "excerpt": "Each layer has self-attention and a feed-forward block.",
                },
            ]
        return res


class TestScreenSwarmMetaFiltering(unittest.TestCase):
    def test_screen_swarm_drops_meta_quick_objects_and_heroes(self):
        events = []
        lock = threading.Lock()

        def _emit(name, payload):
            with lock:
                events.append((name, payload))

        out = se.stream_screen_swarm(emit=_emit, client=_MetaQuickClient(), **_SCREEN_KW)
        terms = [q["term"] for q in out["quick_objects"]]
        self.assertEqual(terms, ["Scaled Dot-Product Attention", "Encoder Stack"])
        # Hero rig + top-up floor (2 rigs) — both built only from clean concept terms.
        self.assertEqual(len(out["cards"]), 2)
        self.assertEqual(
            {c["term"] for c in out["cards"]},
            {"Scaled Dot-Product Attention", "Encoder Stack"},
        )
        for c in out["cards"]:
            self.assertFalse(se._is_meta_text(c["term"]))
        for name, payload in events:
            if name == "quick_object":
                self.assertFalse(se._is_meta_text(payload["term"]))
                self.assertFalse(se._is_meta_text(payload["tag"]))
                self.assertFalse(se._is_meta_text(payload["quick_explain"]))


class TestDomainRelevanceRouting(unittest.TestCase):
    def test_software_concepts_never_use_physical_rigs(self):
        import swarm_engine as se
        ctx = ("The Transformer replaces recurrence with attention. An encoder maps the input sequence "
               "into contextual representations; a decoder generates outputs one token at a time. "
               "Multi-head attention runs several heads in parallel and each layer adds a feed-forward network.")
        for kind in ("MECHANISM", "CYCLE", "CIRCUIT", "WAVE", "STATES"):
            k2, t2 = se._coerce_kind_theme(kind, "mechanical", ctx)
            self.assertIn(k2, ("FLOW", "STACK", "COMPARE"))
            self.assertEqual(t2, "compute")
        self.assertEqual(se._coerce_kind_theme("MECHANISM", "mechanical", ctx)[0], "STACK")
        attn_ctx = "Attention(Q, K, V) = softmax(QK^T / sqrt(d_k)) V. Queries and keys compute similarity scores; softmax turns them into weights over values."
        self.assertEqual(se._coerce_kind_theme("MECHANISM", "mechanical", attn_ctx), ("FLOW", "compute"))
        # Genuine physical content keeps its rig.
        hp = "A heat pump moves refrigerant around a closed loop with a compressor, condenser and expansion valve; it absorbs ambient heat even in winter."
        self.assertEqual(se._coerce_kind_theme("CYCLE", "thermal", hp), ("CYCLE", "thermal"))
        self.assertEqual(se._coerce_kind_theme("MECHANISM", "mechanical", "A garbage disposal uses a motor, blunt impellers and a shredder ring."), ("MECHANISM", "mechanical"))


if __name__ == "__main__":
    unittest.main()
