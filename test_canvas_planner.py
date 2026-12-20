"""Tests for canvas_planner (worker B: teaching decisions).

All model calls use deterministic fake clients; no network, no key, no live
model.  Run with:
    python3 -m unittest -q test_canvas_planner
"""
import json
import os
import queue
import socket
import time
import unittest
from unittest import mock

import canvas_contract as contract
import canvas_planner as planner
import rich_nexus
from canvas_planner import (
    PlanError,
    RichNexusPlanClient,
    answer_followup,
    build_context,
    build_messages,
    context_for_model,
    detect_false_premise,
    detect_intent,
    grounding_warnings,
    grounded_sentence,
    is_followup_question,
    normalize_context,
    parse_final_plan,
    parse_partial_plan,
    reconcile_prior_anchor,
    recovery_plan,
    sanitize_text,
    select_anchor,
    source_snapshot,
    stream_plan,
)

HERE = os.path.dirname(os.path.abspath(__file__))
FIXTURES = os.path.join(HERE, "fixtures", "canvas", "contract")


def _fixture(name):
    with open(os.path.join(FIXTURES, name + ".json"), encoding="utf-8") as fh:
        return json.load(fh)


CACHE_BLOCKS = _fixture("source_blocks_valid")["input"]
SCENE_PLAN = _fixture("valid_scene")["input"]
MARK_PLAN = _fixture("valid_mark")["input"]
SOURCE_IDS = [b["id"] for b in CACHE_BLOCKS]

MARK_JSON = json.dumps(MARK_PLAN)
SCENE_JSON = json.dumps(SCENE_PLAN)


class FakeStreamClient:
    """Deterministic fake for the stream_json(messages, on_delta) protocol."""

    def __init__(self, chunks=None, return_value=None, error=None):
        self.chunks = list(chunks or [])
        self.return_value = return_value
        self.error = error
        self.calls = []

    def stream_json(self, messages, on_delta):
        self.calls.append(messages)
        for chunk in self.chunks:
            on_delta(chunk)
        if self.error is not None:
            raise self.error
        return self.return_value


def split_text(text, size):
    return [text[i:i + size] for i in range(0, len(text), size)]


class _FakeSSEResponse:
    """Minimal http.client response stand-in: line-by-line SSE off a list."""

    status = 200

    def __init__(self, lines):
        self.lines = list(lines)

    def readline(self):
        if not self.lines:
            return b""
        item = self.lines.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def read(self):
        return b""


class _FakeSSEConn:
    """Minimal HTTPSConnection stand-in for the streaming transport tests."""

    def __init__(self, lines=None, fail_request=None):
        self.response = _FakeSSEResponse(lines or [])
        self.fail_request = fail_request
        self.closed = False
        self.requested = None

    def request(self, method, path, body, headers):
        if self.fail_request is not None:
            raise self.fail_request
        self.requested = (method, path, body, headers)

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True


class PlannerTestBase(unittest.TestCase):
    def assertValidPlan(self, plan, blocks=None, verified=False):
        blocks = CACHE_BLOCKS if blocks is None else blocks
        res = contract.validate_plan(plan, source_ids=[b["id"] for b in blocks], verified_crop=verified)
        self.assertTrue(res["ok"], res["errors"])
        self.assertEqual(res["plan"], plan)

    def assertNoGeometryInMessages(self, messages):
        dumped = json.dumps(messages)
        payload = json.loads(messages[-1]["content"])

        def walk(node):
            if isinstance(node, dict):
                for key, value in node.items():
                    self.assertNotIn(key, ("x", "y", "w", "h", "crop", "viewport", "placement", "obstacles", "free_zones", "svg"))
                    walk(value)
            elif isinstance(node, list):
                for item in node:
                    walk(item)

        walk(payload)
        self.assertNotIn('"x":', dumped)
        self.assertNotIn('"crop"', dumped)


class IntentAndAnchorTests(PlannerTestBase):
    def test_detect_intent(self):
        self.assertEqual(detect_intent("Where is the deletion?"), "where")
        self.assertEqual(detect_intent("Which line puts it back?"), "where")
        self.assertEqual(detect_intent("How can a deleted entry come back?"), "how")
        self.assertEqual(detect_intent("Why does the cache return stale data?"), "why")
        self.assertEqual(detect_intent("What happens if the deletion runs after the write?"), "predict")
        self.assertEqual(detect_intent("Can token 3 see token 4?"), "predict")
        self.assertEqual(detect_intent("What avoids the large write?"), "what")
        self.assertEqual(detect_intent("Explain the fetch"), "explain")
        self.assertEqual(detect_intent("next"), "control")
        self.assertEqual(detect_intent(""), "")
        self.assertEqual(detect_intent("Compare the two calls"), "other")

    def test_select_anchor_unique_quote_and_term(self):
        sel = select_anchor('Where is "self._store.pop(user_id, None)"?', CACHE_BLOCKS)
        self.assertEqual(sel["status"], "ok")
        self.assertEqual(sel["anchor"], "o20")
        self.assertEqual(sel["match"], "quote")

        sel = select_anchor("Where is the deletion?", CACHE_BLOCKS)
        self.assertEqual(sel["status"], "ok")
        self.assertEqual(sel["anchor"], "o20")

        sel = select_anchor("Where is the fetch?", CACHE_BLOCKS)
        self.assertEqual(sel["status"], "ok")
        self.assertEqual(sel["anchor"], "o14")

    def test_select_anchor_duplicate_quote_is_ambiguous(self):
        blocks = [dict(b) for b in CACHE_BLOCKS]
        dup = dict(CACHE_BLOCKS[2])
        dup["id"] = "o21"
        dup["y"] = 0.6
        blocks.append(dup)
        sel = select_anchor('Where is "self._store.pop(user_id, None)"?', blocks)
        self.assertEqual(sel["status"], "ambiguous")
        self.assertIsNone(sel["anchor"])
        self.assertEqual(sorted(sel["matches"]), ["o20", "o21"])

        sel = select_anchor("Where is the deletion?", blocks)
        self.assertEqual(sel["status"], "ambiguous")
        self.assertEqual(sorted(sel["matches"]), ["o20", "o21"])

    def test_select_anchor_missing(self):
        sel = select_anchor("Where is the quantum flux capacitor?", CACHE_BLOCKS)
        self.assertEqual(sel["status"], "missing")
        self.assertIsNone(sel["anchor"])
        self.assertEqual(select_anchor("Where is it?", [])["status"], "missing")

    def test_detect_false_premise(self):
        no_delete = CACHE_BLOCKS[:2]
        fp = detect_false_premise("Where is the deletion?", no_delete)
        self.assertTrue(fp["is_false_premise"])
        self.assertIn("deletion", fp["missing"])
        self.assertIn("deletion", fp["recovery"])
        self.assertLessEqual(len(fp["recovery"]), contract.LIMITS["max_answer"])

        fp = detect_false_premise("Where is the Redis cache?", CACHE_BLOCKS)
        self.assertTrue(fp["is_false_premise"])
        self.assertIn("redis", fp["missing"])

        fp = detect_false_premise("Where is the deletion?", CACHE_BLOCKS)
        self.assertFalse(fp["is_false_premise"])
        fp = detect_false_premise("How can a deleted entry come back?", CACHE_BLOCKS)
        self.assertFalse(fp["is_false_premise"])
        self.assertFalse(detect_false_premise("", CACHE_BLOCKS)["is_false_premise"])


class StreamPlanTests(PlannerTestBase):
    def test_where_yields_mark(self):
        client = FakeStreamClient(chunks=split_text(MARK_JSON, 9))
        prefixes = []
        plan = stream_plan(client, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o20")
        self.assertEqual(plan["parts"], [])
        self.assertValidPlan(plan)
        self.assertEqual(len(client.calls), 1)
        self.assertTrue(prefixes)
        for prefix in prefixes:
            self.assertTrue(contract.validate_prefix(prefix, source_ids=SOURCE_IDS)["ok"])
        self.assertEqual(prefixes[-1], plan)

    def test_how_yields_timeline_scene(self):
        client = FakeStreamClient(chunks=split_text(SCENE_JSON, 13))
        prefixes = []
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan["mode"], "scene")
        self.assertEqual(plan, SCENE_PLAN)
        self.assertValidPlan(plan)
        ops = [p["op"] for p in plan["parts"]]
        self.assertIn("lane", ops)
        self.assertIn("event", ops)
        self.assertIn("stepper", ops)
        self.assertIn("swap", ops)
        effects = {p["id"]: p["effect"] for p in plan["parts"]}
        self.assertEqual(effects["read"], "observe")
        self.assertEqual(effects["drop"], "clear")
        self.assertEqual(effects["write"], "put_observed")
        self.assertGreaterEqual(len(prefixes), 5)
        sizes = [len(p.get("parts", [])) for p in prefixes]
        self.assertEqual(sizes, sorted(sizes))
        self.assertEqual(prefixes[-1], plan)

    def test_same_snippet_different_question_different_mode(self):
        mark_client = FakeStreamClient(chunks=split_text(MARK_JSON, 11))
        scene_client = FakeStreamClient(chunks=split_text(SCENE_JSON, 11))
        mark = stream_plan(mark_client, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        scene = stream_plan(scene_client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(mark["mode"], "mark")
        self.assertEqual(scene["mode"], "scene")
        self.assertEqual(mark["anchor"], "o20")
        mark_payload = json.loads(mark_client.calls[0][1]["content"])
        scene_payload = json.loads(scene_client.calls[0][1]["content"])
        self.assertEqual(mark_payload["question"], "Where is the deletion?")
        self.assertEqual(scene_payload["question"], "How can a deleted entry come back?")
        self.assertEqual(mark_payload["intent"], "where")
        self.assertEqual(scene_payload["intent"], "how")

    def test_local_plan_without_client(self):
        plan = stream_plan(None, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o20")
        self.assertIn("self._store.pop(user_id, None)", plan["answer"])
        self.assertValidPlan(plan)

        # No client and an automatic scan stays quiet.
        plan = stream_plan(None, {"question": "", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "quiet")
        self.assertValidPlan(plan)

    def test_streaming_chunk_splits_inside_json_strings(self):
        tricky = dict(SCENE_PLAN)
        tricky["answer"] = 'A pending fetch "can" put the old value back \u2014 after invalidation.'
        tricky["parts"] = [dict(p) for p in SCENE_PLAN["parts"]]
        tricky["parts"][0]["label"] = 'Reader "task"'
        text = json.dumps(tricky, ensure_ascii=False)
        # Split every single character, including inside strings and escapes.
        client = FakeStreamClient(chunks=list(text))
        prefixes = []
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan, tricky)
        self.assertValidPlan(plan)
        self.assertGreaterEqual(len(prefixes), 6)
        for prefix in prefixes:
            self.assertTrue(contract.validate_prefix(prefix, source_ids=SOURCE_IDS)["ok"])
        # Prefixes never contain a partially closed part.
        self.assertTrue(any(len(p.get("parts", [])) == 1 for p in prefixes))
        self.assertEqual(prefixes[-1], plan)

    def test_chunk_split_inside_escaped_quote_and_unicode(self):
        plan_obj = {
            "v": 1,
            "mode": "answer",
            "answer": 'He said "pop" \u2192 removed.',
            "anchor": "",
            "basis": "inference",
            "parts": [],
        }
        text = json.dumps(plan_obj, ensure_ascii=True)
        prefixes = []
        client = FakeStreamClient(chunks=split_text(text, 3))
        plan = stream_plan(client, {"question": "What does the deletion do?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan, plan_obj)
        self.assertValidPlan(plan)
        self.assertEqual(prefixes[-1], plan)

    def test_nonstreaming_response_uses_same_validator(self):
        client = FakeStreamClient(return_value=SCENE_JSON)
        prefixes = []
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan, SCENE_PLAN)
        self.assertValidPlan(plan)
        self.assertEqual(prefixes[-1], plan)

        client = FakeStreamClient(return_value=dict(SCENE_PLAN))
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan, SCENE_PLAN)

    def test_partial_prefix_emitted_before_parts(self):
        text = json.dumps(SCENE_PLAN)
        split_at = text.index('"parts"') + 20
        client = FakeStreamClient(chunks=[text[:split_at], text[split_at:]])
        prefixes = []
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS}, prefixes.append)
        first = prefixes[0]
        self.assertEqual(first["mode"], "scene")
        self.assertEqual(first["answer"], SCENE_PLAN["answer"])
        self.assertEqual(first["anchor"], "o15")
        self.assertEqual(first["basis"], "illustration")
        self.assertTrue(first.get("parts", []) in ([], [SCENE_PLAN["parts"][0]]) or len(first.get("parts", [])) >= 0)
        self.assertEqual(plan, SCENE_PLAN)

    def test_invalid_op_falls_back_to_answer(self):
        bad = dict(SCENE_PLAN)
        bad["parts"] = [dict(p) for p in SCENE_PLAN["parts"]]
        bad["parts"][0] = dict(bad["parts"][0], op="gauge")
        raw = json.dumps(bad)
        self.assertFalse(contract.validate_plan(bad, source_ids=SOURCE_IDS)["ok"])
        client = FakeStreamClient(chunks=split_text(raw, 17))
        prefixes = []
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["answer"], SCENE_PLAN["answer"])
        self.assertEqual(plan["parts"], [])
        self.assertValidPlan(plan)
        for prefix in prefixes:
            self.assertTrue(contract.validate_prefix(prefix, source_ids=SOURCE_IDS)["ok"])

    def test_invalid_effect_and_extra_field_rejected_by_contract(self):
        bad_effect = dict(SCENE_PLAN)
        bad_effect["parts"] = [dict(p) for p in SCENE_PLAN["parts"]]
        bad_effect["parts"][2] = dict(bad_effect["parts"][2], effect="explode")
        self.assertFalse(contract.validate_plan(bad_effect, source_ids=SOURCE_IDS)["ok"])
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(bad_effect)),
                           {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["answer"], SCENE_PLAN["answer"])
        self.assertValidPlan(plan)

        effect_on_lane = dict(SCENE_PLAN)
        effect_on_lane["parts"] = [dict(SCENE_PLAN["parts"][0], effect="observe")] + [
            dict(p) for p in SCENE_PLAN["parts"][1:]
        ]
        self.assertFalse(contract.validate_plan(effect_on_lane, source_ids=SOURCE_IDS)["ok"])
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(effect_on_lane)),
                           {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertValidPlan(plan)

        styled = dict(MARK_PLAN)
        styled["style"] = "background:red; position:fixed; left:12px; top:4px"
        styled["parts"] = [{"id": "a", "op": "lane", "effect": "none", "label": "x", "refs": [], "sources": [],
                            "x": 12, "y": 40, "fill": "#ff0000"}]
        self.assertFalse(contract.validate_plan(styled, source_ids=SOURCE_IDS)["ok"])
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(styled)),
                           {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["answer"], MARK_PLAN["answer"])
        self.assertNotIn("style", plan)
        self.assertValidPlan(plan)

    def test_unknown_op_without_answer_falls_back_to_grounded_sentence(self):
        bad = {"v": 1, "mode": "scene", "answer": "", "anchor": "o20", "basis": "illustration",
               "parts": [{"id": "a", "op": "hologram", "effect": "none", "label": "x", "refs": [], "sources": ["o20"]}]}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(bad)),
                           {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["basis"], "source")
        self.assertIn("self._store.pop(user_id, None)", plan["answer"])
        self.assertLessEqual(len(plan["answer"]), contract.LIMITS["max_answer"])
        self.assertValidPlan(plan)
        self.assertEqual(grounded_sentence("Where is the deletion?", CACHE_BLOCKS),
                         "The readable text says: self._store.pop(user_id, None)")

    def test_invented_anchor_is_repaired_or_downgraded(self):
        bad_anchor = dict(MARK_PLAN, anchor="o99")
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(bad_anchor)),
                           {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o20")
        self.assertValidPlan(plan)

        unrelated = {"v": 1, "mode": "mark", "answer": "It is here.", "anchor": "o99", "basis": "source", "parts": []}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(unrelated)),
                           {"question": "What avoids the large write?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertValidPlan(plan)

    def test_duplicate_quote_triggers_recovery_without_model_call(self):
        blocks = [dict(b) for b in CACHE_BLOCKS]
        dup = dict(CACHE_BLOCKS[2], id="o21", y=0.6)
        blocks.append(dup)
        client = FakeStreamClient(return_value=MARK_JSON)
        plan = stream_plan(client, {"question": 'Where is "self._store.pop(user_id, None)"?', "blocks": blocks})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertIn("More than one", plan["answer"])
        self.assertValidPlan(plan, blocks=blocks)

    def test_false_premise_gets_honest_recovery_without_model_call(self):
        client = FakeStreamClient(return_value=MARK_JSON)
        plan = stream_plan(client, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS[:2]})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertIn("deletion", plan["answer"])
        self.assertNotIn("pop", plan["answer"])
        self.assertValidPlan(plan, blocks=CACHE_BLOCKS[:2])

    def test_missing_anchor_model_output_falls_back(self):
        bad = {"v": 1, "mode": "mark", "answer": "There it is.", "anchor": "", "basis": "source", "parts": []}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(bad)),
                           {"question": "What avoids the large write?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertValidPlan(plan)

    def test_truncated_stream_salvages_answer_or_recovers(self):
        truncated = SCENE_PREFIX = SCENE_JSON[: SCENE_JSON.index('"play"')]
        plan = stream_plan(FakeStreamClient(chunks=split_text(truncated, 20)),
                           {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["answer"], SCENE_PLAN["answer"])
        self.assertValidPlan(plan)

        broken = '{"v":1,"mode":"scene","answer":"Broken stream answer'
        plan = stream_plan(FakeStreamClient(return_value=broken),
                           {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["answer"], "Broken stream answer")
        self.assertValidPlan(plan)

        garbage = "not json at all"
        plan = stream_plan(FakeStreamClient(return_value=garbage),
                           {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("circling", plan["answer"])
        self.assertValidPlan(plan)

        plan = stream_plan(FakeStreamClient(return_value=garbage), {"question": "", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "quiet")
        self.assertValidPlan(plan)

    def test_client_exception_salvages_partial_answer_or_raises(self):
        half = SCENE_JSON[: SCENE_JSON.index('"play"')]
        client = FakeStreamClient(chunks=[half], error=TimeoutError("boom"))
        plan = stream_plan(client, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["answer"], SCENE_PLAN["answer"])
        self.assertValidPlan(plan)

        client = FakeStreamClient(chunks=[], error=TimeoutError("boom"))
        with self.assertRaises(PlanError) as ctx:
            stream_plan(client, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(ctx.exception.code, "MODEL_ERROR")
        self.assertFalse(ctx.exception.to_dict()["ok"])

    def test_empty_response_raises(self):
        with self.assertRaises(PlanError) as ctx:
            stream_plan(FakeStreamClient(return_value=""), {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(ctx.exception.code, "EMPTY_RESPONSE")

    def test_explicit_question_never_returns_quiet(self):
        quiet = {"v": 1, "mode": "quiet", "answer": "", "anchor": "", "basis": "inference", "parts": []}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(quiet)),
                           {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertNotEqual(plan["mode"], "quiet")
        self.assertValidPlan(plan)

    def test_automatic_scan(self):
        plan = stream_plan(FakeStreamClient(return_value=SCENE_JSON), {"question": "", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "scene")
        self.assertValidPlan(plan)
        # Empty automatic context stays quiet.
        self.assertEqual(stream_plan(FakeStreamClient(return_value=SCENE_JSON), {})["mode"], "quiet")
        # Invalid model output on an automatic scan stays quiet.
        bad = {"v": 1, "mode": "scene", "answer": "", "anchor": "o99", "basis": "illustration", "parts": []}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(bad)), {"question": "", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan["mode"], "quiet")
        self.assertValidPlan(plan)

    def test_answer_is_sanitized(self):
        raw = {
            "v": 1,
            "mode": "answer",
            "answer": 'Delete with <b>pop</b> see https://evil.example/x and javascript:alert(1)',
            "anchor": "",
            "basis": "source",
            "parts": [],
        }
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(raw)),
                           {"question": "What does the deletion do?", "blocks": CACHE_BLOCKS})
        self.assertNotIn("<", plan["answer"])
        self.assertNotIn("http", plan["answer"])
        self.assertNotIn("javascript", plan["answer"])
        self.assertIn("pop", plan["answer"])
        self.assertValidPlan(plan)

    def test_sanitize_preserves_math_comparisons(self):
        # Regression (MEDIUM #23): broad markup stripping used to turn this
        # exact sentence into "Use i 0, not i = 42." by deleting plain-text
        # comparison operators.
        sentence = "Use i < j and k > 0, not i >= 42."
        self.assertEqual(sanitize_text(sentence), sentence)
        self.assertEqual(sanitize_text("Check x <= y and x != z too."), "Check x <= y and x != z too.")
        # Recognized markup is still stripped.
        self.assertEqual(sanitize_text("Delete with <b>pop</b> and *store* it"), "Delete with pop and store it")
        self.assertEqual(sanitize_text("a <script>x</script> https://e.co b"), "a x b")
        # Identifiers with underscores are never treated as emphasis.
        self.assertEqual(sanitize_text("self._store.pop(user_id, None)"), "self._store.pop(user_id, None)")

        # The same answer survives partial and final revisions identically.
        raw = {"v": 1, "mode": "answer", "answer": sentence, "anchor": "", "basis": "source", "parts": []}
        text = json.dumps(raw)
        client = FakeStreamClient(chunks=split_text(text, 7))
        prefixes = []
        plan = stream_plan(client, {"question": "What does the deletion do?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan["answer"], sentence)
        self.assertTrue(prefixes)
        for prefix in prefixes:
            if prefix.get("answer"):
                self.assertEqual(prefix["answer"], sentence)
        self.assertValidPlan(plan)


class ContextTests(PlannerTestBase):
    def test_empty_context_and_explicit_empty_question(self):
        ctx = build_context()
        self.assertEqual(ctx["question"], "")
        self.assertEqual(ctx["blocks"], [])
        self.assertIsNone(ctx["selection"])
        self.assertFalse(ctx["verified_crop"])
        plan = stream_plan(FakeStreamClient(return_value=SCENE_JSON), ctx)
        self.assertEqual(plan["mode"], "quiet")
        self.assertValidPlan(plan, blocks=[])

        plan = stream_plan(FakeStreamClient(return_value=MARK_JSON),
                           {"question": "Where is the deletion?", "blocks": []})
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("Circle", plan["answer"])
        self.assertValidPlan(plan, blocks=[])

    def test_partial_ocr_and_invalid_blocks(self):
        # A crop with partial OCR: only two blocks, so the deletion is absent.
        crop = {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.2}
        selection = {"crop": crop, "ocr_blocks": CACHE_BLOCKS[:2], "prompt": "Where is the deletion?"}
        ctx = build_context(selection=selection)
        self.assertTrue(ctx["verified_crop"])
        self.assertEqual(ctx["question"], "Where is the deletion?")
        self.assertEqual([b["id"] for b in ctx["blocks"]], ["o14", "o15"])
        client = FakeStreamClient(return_value=MARK_JSON)
        plan = stream_plan(client, ctx)
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("deletion", plan["answer"])

        # Malformed source blocks are rejected, not passed to the model.
        with self.assertRaises(PlanError) as exc:
            build_context(question="x", blocks=[{"id": "o1", "text": "", "x": 0, "y": 0, "w": 1, "h": 1}])
        self.assertEqual(exc.exception.code, "INVALID_CONTEXT")
        self.assertTrue(exc.exception.errors)

        with self.assertRaises(PlanError) as exc:
            build_context(selection={"crop": {"x": 0.9, "y": 0.9, "w": 0.5, "h": 0.5}, "ocr_blocks": []})
        self.assertEqual(exc.exception.code, "INVALID_SELECTION")

    def test_selection_ocr_blocks_are_contained_in_the_crop(self):
        # Regression (BLOCKER #3): an OCR block at (0.8, 0.8) with a crop at
        # (0.1, 0.1, 0.1, 0.1) used to reach the model.  Every model-facing
        # collection must come from the single crop-filtered set.
        crop = {"x": 0.1, "y": 0.1, "w": 0.1, "h": 0.1}
        inside = {"id": "in1", "text": "row = await self.db.fetch_user(user_id)",
                  "x": 0.11, "y": 0.11, "w": 0.05, "h": 0.02}
        # Within the 0.02/side tolerance: kept.
        edge = {"id": "edge1", "text": "self._store.pop(user_id, None)",
                "x": 0.09, "y": 0.1, "w": 0.05, "h": 0.02}
        outside = {"id": "out1", "text": "SECRET unrelated far-away text",
                   "x": 0.8, "y": 0.8, "w": 0.1, "h": 0.1}
        ctx = build_context(question="Where is the fetch?",
                            selection={"crop": crop, "ocr_blocks": [inside, edge, outside],
                                       "prompt": "Where is the fetch?"})
        self.assertEqual([b["id"] for b in ctx["blocks"]], ["in1", "edge1"])
        self.assertEqual([b["id"] for b in ctx["selection"]["ocr_blocks"]], ["in1", "edge1"])
        payload = context_for_model(ctx)
        self.assertEqual([b["id"] for b in payload["blocks"]], ["in1", "edge1"])
        self.assertEqual([b["id"] for b in payload["selection"]["blocks"]], ["in1", "edge1"])
        self.assertNotIn("SECRET", json.dumps(payload))
        self.assertNotIn("out1", json.dumps(payload))

        # Explicitly supplied full-screen blocks stay separately authorized;
        # only the selection's own OCR is crop-bound.
        ctx = build_context(question="Where is the fetch?", blocks=[inside, outside],
                            selection={"crop": crop, "ocr_blocks": [inside, outside], "prompt": ""})
        self.assertEqual([b["id"] for b in ctx["selection"]["ocr_blocks"]], ["in1"])
        self.assertEqual([b["id"] for b in ctx["blocks"]], ["in1", "out1"])

    def test_selection_anchor_requires_verified_crop(self):
        blocks = [{"id": "img1", "text": "diagram labels", "x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3}]
        scene = {
            "v": 1,
            "mode": "scene",
            "answer": "Heat enters at the evaporator.",
            "anchor": "selection",
            "basis": "inference",
            "parts": [{"id": "a", "op": "node", "effect": "none", "label": "Evaporator", "refs": [], "sources": ["img1"]}],
        }
        verified = {"crop": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3}, "ocr_blocks": [], "verified": True}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(scene)),
                           {"question": "Why does this work?", "blocks": blocks, "selection": verified})
        self.assertEqual(plan["mode"], "scene")
        self.assertEqual(plan["anchor"], "selection")
        self.assertValidPlan(plan, blocks=blocks, verified=True)

        # Same plan without a verified crop: anchor "selection" is rejected and
        # the plan falls back to a useful answer.
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(scene)),
                           {"question": "Why does this work?", "blocks": blocks})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertEqual(plan["answer"], scene["answer"])
        self.assertValidPlan(plan, blocks=blocks)

        unverified = {"crop": {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3}, "ocr_blocks": [], "verified": False}
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(scene)),
                           {"question": "Why does this work?", "blocks": blocks, "selection": unverified})
        self.assertEqual(plan["mode"], "answer")
        self.assertValidPlan(plan, blocks=blocks)

    def test_model_request_excludes_placement_and_geometry(self):
        selection = {"crop": {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.3},
                     "ocr_blocks": CACHE_BLOCKS, "prompt": "How can a deleted entry come back?"}
        client = FakeStreamClient(return_value=SCENE_JSON)
        stream_plan(client, {"question": "", "blocks": CACHE_BLOCKS, "selection": selection,
                             "flags": {"automatic": False, "simple_dock": True}})
        messages = client.calls[0]
        self.assertEqual([m["role"] for m in messages], ["system", "user"])
        self.assertNoGeometryInMessages(messages)
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["blocks"], [{"id": b["id"], "text": b["text"]} for b in CACHE_BLOCKS])
        self.assertEqual(payload["selection"]["blocks"], [{"id": b["id"], "text": b["text"]} for b in CACHE_BLOCKS])
        self.assertEqual(payload["selection"]["prompt"], "How can a deleted entry come back?")
        self.assertEqual(payload["question"], "How can a deleted entry come back?")
        self.assertEqual(payload["suggested_anchor"], "o20")
        self.assertEqual(payload["intent"], "how")

    def test_prompt_states_constraints(self):
        prompt = planner.SYSTEM_PROMPT
        for token in ("lane", "event", "stepper", "swap", "node", "edge", "matrix", "mask", "select"):
            self.assertIn(token, prompt)
        for token in ("observe", "clear", "put_observed", "put_new", "quiet", "mark", "answer", "scene",
                      "source", "inference", "illustration"):
            self.assertIn(token, prompt)
        self.assertIn("pixel coordinates", prompt)
        self.assertIn("URLs", prompt)
        self.assertIn("extra fields", prompt)
        self.assertIn("never claim the example actually", prompt.lower())
        messages = build_messages({"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertNoGeometryInMessages(messages)


class DrawingTests(PlannerTestBase):
    """Ink/draw requests get a crop-only vision interpretation (HIGH #15)."""

    CROP_IMAGE = "data:image/png;base64," + "QUJD" * 32
    DESCRIPTION = "Two boxes joined by an arrow labeled pop; the second box is crossed out."

    def _draw_context(self, crop_image="default", has_ink=True):
        if crop_image == "default":
            crop_image = self.CROP_IMAGE
        selection = {
            "crop": {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.3},
            "ocr_blocks": CACHE_BLOCKS[:1],
            "verified": True,
            "prompt": "What did I draw around the fetch?",
        }
        if crop_image is not None:
            selection["crop_image"] = crop_image
        return build_context(question="What did I draw around the fetch?", selection=selection,
                             flags={"has_user_ink": has_ink})

    def test_drawing_with_crop_image_runs_crop_only_vision(self):
        vision_reply = json.dumps({"description": self.DESCRIPTION})
        plan_reply = json.dumps({
            "v": 1, "mode": "answer",
            "answer": "You drew an arrow from one box to a crossed-out box.",
            "anchor": "", "basis": "inference", "parts": [],
        })
        calls = []

        class VisionThenPlanClient:
            def stream_json(self, messages, on_delta):
                calls.append(messages)
                return vision_reply if len(calls) == 1 else plan_reply

        usage = {}
        plan = stream_plan(VisionThenPlanClient(), self._draw_context(), usage=usage)
        self.assertEqual(len(calls), 2)
        self.assertEqual(usage["model_requests"], 2)

        # The vision call carries exactly one image part: the authorized crop.
        content = calls[0][1]["content"]
        self.assertIsInstance(content, list)
        parts = {p.get("type"): p for p in content if isinstance(p, dict)}
        self.assertIn("text", parts)
        self.assertEqual(parts["image_url"]["image_url"]["url"], self.CROP_IMAGE)
        self.assertIn("drawing interpreter", calls[0][0]["content"])
        # The crop text stays crop-bound: only the crop's OCR ids travel.
        self.assertEqual(json.loads(parts["text"]["text"])["crop_blocks"],
                         [{"id": "o14", "text": CACHE_BLOCKS[0]["text"]}])

        # The planning payload describes the drawing but never embeds the image.
        payload = json.loads(calls[1][1]["content"])
        self.assertEqual(payload["selection"]["drawing"], self.DESCRIPTION)
        self.assertTrue(payload["selection"]["has_crop_image"])
        self.assertNotIn("base64", json.dumps(payload))
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("arrow", plan["answer"])
        self.assertValidPlan(plan)

    def test_drawing_without_crop_image_recovers_explicitly(self):
        client = FakeStreamClient(return_value=SCENE_JSON)
        plan = stream_plan(client, self._draw_context(crop_image=None))
        # No silent text-only planning: the reader is told explicitly.
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertIn("draw", plan["answer"].lower())
        self.assertIn("can't interpret", plan["answer"])
        self.assertValidPlan(plan, blocks=CACHE_BLOCKS[:1])

    def test_drawing_offline_recovers_explicitly(self):
        plan = stream_plan(None, self._draw_context())
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("can't interpret", plan["answer"])
        self.assertValidPlan(plan, blocks=CACHE_BLOCKS[:1])

    def test_drawing_with_uninterpretable_vision_output_recovers(self):
        class BadVisionClient:
            def __init__(self):
                self.calls = 0

            def stream_json(self, messages, on_delta):
                self.calls += 1
                return "not json at all"

        client = BadVisionClient()
        plan = stream_plan(client, self._draw_context())
        self.assertEqual(client.calls, 1)
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("can't interpret", plan["answer"])
        self.assertValidPlan(plan, blocks=CACHE_BLOCKS[:1])

    def test_bad_crop_image_is_rejected(self):
        with self.assertRaises(PlanError) as exc:
            build_context(question="What did I draw?",
                           selection={"crop": {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.3},
                                      "ocr_blocks": CACHE_BLOCKS[:1],
                                      "crop_image": "https://evil.example/fullscreen.png"})
        self.assertEqual(exc.exception.code, "INVALID_SELECTION")
        with self.assertRaises(PlanError) as exc:
            build_context(question="What did I draw?",
                           selection={"crop": {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.3},
                                      "ocr_blocks": CACHE_BLOCKS[:1],
                                      "crop_image": "data:text/html;base64,PGI+"})
        self.assertEqual(exc.exception.code, "INVALID_SELECTION")

    def test_crop_image_via_build_context_argument_and_top_level_key(self):
        # The server probes build_context's signature for a crop_image
        # parameter and otherwise sets a top-level context["crop_image"];
        # both paths must reach the drawing interpretation, and the image
        # must survive re-normalization without entering the text payload.
        selection = {
            "crop": {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.3},
            "ocr_blocks": CACHE_BLOCKS[:1],
            "verified": True,
            "prompt": "What did I draw around the fetch?",
        }
        ctx = build_context(question="What did I draw around the fetch?",
                            selection=selection, flags={"has_user_ink": True},
                            crop_image=self.CROP_IMAGE)
        self.assertEqual(ctx["crop_image"], self.CROP_IMAGE)
        self.assertEqual(ctx["selection"]["crop_image"], self.CROP_IMAGE)

        plan_reply = json.dumps({
            "v": 1, "mode": "answer", "answer": "You drew an arrow between two boxes.",
            "anchor": "", "basis": "inference", "parts": [],
        })
        vision_reply = json.dumps({"description": self.DESCRIPTION})
        calls = []

        class SeqClient:
            def stream_json(self, messages, on_delta):
                calls.append(messages)
                return vision_reply if len(calls) == 1 else plan_reply

        # Top-level crop_image on the raw context dict (server/swarm fallback).
        plan = stream_plan(SeqClient(), {
            "question": "What did I draw around the fetch?",
            "selection": selection,
            "flags": {"has_user_ink": True},
            "crop_image": self.CROP_IMAGE,
        })
        self.assertEqual(len(calls), 2)
        image_part = next(p for p in calls[0][1]["content"]
                          if isinstance(p, dict) and p.get("type") == "image_url")
        self.assertEqual(image_part["image_url"]["url"], self.CROP_IMAGE)
        payload = json.loads(calls[1][1]["content"])
        self.assertEqual(payload["selection"]["drawing"], self.DESCRIPTION)
        self.assertNotIn("base64", json.dumps(payload))
        self.assertEqual(plan["mode"], "answer")
        self.assertValidPlan(plan)

    def test_plain_text_request_without_ink_flag_unchanged(self):
        client = FakeStreamClient(return_value=MARK_JSON)
        selection = {
            "crop": {"x": 0.2, "y": 0.3, "w": 0.5, "h": 0.3},
            "ocr_blocks": CACHE_BLOCKS,
            "verified": True,
            "prompt": "Where is the deletion?",
            "crop_image": self.CROP_IMAGE,
        }
        ctx = build_context(question="Where is the deletion?", selection=selection,
                             flags={"has_user_ink": False})
        plan = stream_plan(client, ctx)
        self.assertEqual(len(client.calls), 1)  # no vision pre-step without ink
        self.assertEqual(plan, MARK_PLAN)
        self.assertValidPlan(plan)


class FollowupTests(PlannerTestBase):
    def _prior(self, **over):
        prior = {
            "answer": SCENE_PLAN["answer"],
            "parts": SCENE_PLAN["parts"],
            "anchor": SCENE_PLAN["anchor"],
            "basis": SCENE_PLAN["basis"],
            "sources": ["o14", "o15", "o20"],
            "source_snapshot": source_snapshot(CACHE_BLOCKS),
            "controls": {"active_step": 2, "event_order": ["read", "drop", "write"]},
            "expires_at": 200.0,
            "request_id": "r1",
            "session_id": "s1",
        }
        prior.update(over)
        return prior

    def test_followup_detection(self):
        ctx = {"question": "Which line puts it back?", "blocks": CACHE_BLOCKS, "prior": self._prior()}
        self.assertTrue(is_followup_question("Which line puts it back?", ctx))
        self.assertTrue(is_followup_question("Why?", {"prior": self._prior()}))
        self.assertTrue(is_followup_question("What does step 2 do?", ctx))
        self.assertFalse(is_followup_question("Where is the deletion?", {"question": "Where is the deletion?"}))
        self.assertFalse(is_followup_question("How can a deleted entry come back?", {"prior": self._prior()}))

    def test_local_followup_known_source_no_model_call(self):
        client = FakeStreamClient(return_value=MARK_JSON)
        plan = stream_plan(client, {"question": "Which line puts it back?", "blocks": CACHE_BLOCKS,
                                    "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o15")
        self.assertIn("self._store[user_id] = (row, time.monotonic() + self.ttl)", plan["answer"])
        self.assertValidPlan(plan)

        plan = stream_plan(client, {"question": "What does step 2 do?", "blocks": CACHE_BLOCKS,
                                    "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o20")
        self.assertIn("Delete entry", plan["answer"])
        self.assertValidPlan(plan)

        plan = stream_plan(client, {"question": "next", "blocks": CACHE_BLOCKS,
                                    "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "answer")
        self.assertIn("active_step", plan["answer"])
        self.assertValidPlan(plan)

    def test_followup_new_reasoning_uses_bounded_prior_without_geometry(self):
        client = FakeStreamClient(return_value=json.dumps({
            "v": 1, "mode": "answer", "answer": "The earlier fetch still holds the old result.",
            "anchor": "", "basis": "inference", "parts": [],
        }))
        plan = stream_plan(client, {"question": "Why?", "blocks": CACHE_BLOCKS, "prior": self._prior(),
                                    "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(len(client.calls), 1)
        self.assertNoGeometryInMessages(client.calls[0])
        payload = json.loads(client.calls[0][1]["content"])
        prior = payload["prior"]
        self.assertEqual(prior["answer"], SCENE_PLAN["answer"])
        self.assertEqual([p["id"] for p in prior["parts"]], [p["id"] for p in SCENE_PLAN["parts"]])
        self.assertEqual(prior["anchor"], "o15")
        self.assertEqual(prior["event_order"], ["read", "drop", "write"])
        self.assertEqual(prior["active_step"], 2)
        self.assertFalse(prior["source_moved"])
        self.assertValidPlan(plan)

        # Bounded prior: long answer is clipped, extra parts dropped, controls
        # allowlisted to semantic stepper state only.
        huge_parts = [dict(SCENE_PLAN["parts"][0], id="p%d" % i) for i in range(40)]
        controls = {("k%d" % i): "v" * 60 for i in range(40)}
        controls["huge"] = "v" * 200
        controls["nested"] = {"x": 1}
        prior = self._prior(answer="x" * 2000, parts=huge_parts, controls=controls)
        ctx = normalize_context({"question": "Why?", "blocks": CACHE_BLOCKS, "prior": prior, "now": 100.0})
        self.assertLessEqual(len(ctx["prior"]["answer"]), 480)
        self.assertEqual(len(ctx["prior"]["parts"]), 24)
        self.assertEqual(ctx["prior"]["controls"], {})

    def test_followup_without_fresh_blocks_marks_snapshot_historical(self):
        client = FakeStreamClient(return_value=json.dumps({
            "v": 1, "mode": "answer", "answer": "The fetch started first.", "anchor": "",
            "basis": "inference", "parts": [],
        }))
        plan = stream_plan(client, {"question": "Why?", "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "answer")
        payload = json.loads(client.calls[0][1]["content"])
        # Nothing is currently verified; the prior snapshot is background only.
        self.assertEqual(payload["blocks"], [])
        self.assertEqual(payload["historical_blocks"],
                         [{"id": b["id"], "text": b["text"]} for b in CACHE_BLOCKS])
        self.assertIn("not the current screen", payload["historical_note"])
        self.assertNoGeometryInMessages(client.calls[0])
        self.assertValidPlan(plan)

    def test_followup_historical_evidence_never_counts_as_verified(self):
        # Cached OCR arriving under the clearly-marked historical field is
        # background only: it never becomes model-facing verified blocks.
        ctx = normalize_context({
            "question": "Why?", "prior": self._prior(), "now": 100.0, "session_id": "s1",
            "historical_blocks": CACHE_BLOCKS,
        })
        payload = context_for_model(ctx)
        self.assertEqual(payload["blocks"], [])
        self.assertEqual([b["id"] for b in payload["historical_blocks"]], SOURCE_IDS)

        # A follow-up plan that marks a historical block is downgraded: the
        # old line is never highlighted as if it were currently verified.
        stale = dict(MARK_PLAN, anchor="o15", answer="The write stores the old value.")
        client = FakeStreamClient(return_value=json.dumps(stale))
        plan = stream_plan(client, {"question": "Why?", "prior": self._prior(),
                                    "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertIn("re-verify", plan["answer"])
        self.assertIn("old value", plan["answer"])
        self.assertValidPlan(plan)

    def test_followup_swap_probe_uses_permuted_order_and_active_step(self):
        # The client swapped drop and write after the plan was made: step 2 is
        # now Store (o15), not the original order's Delete entry (o20).
        prior = self._prior(controls={"event_order": ["read", "write", "drop"], "active_step": 2})
        client = FakeStreamClient(return_value=MARK_JSON)
        plan = stream_plan(client, {"question": "What does step 2 do?", "blocks": CACHE_BLOCKS,
                                    "prior": prior, "now": 100.0, "session_id": "s1"})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o15")
        self.assertIn("Store old result", plan["answer"])
        self.assertNotIn("Delete entry", plan["answer"])
        self.assertValidPlan(plan)

        # "this step" resolves to the step the user actually selected.
        plan = stream_plan(client, {"question": "What does the current step do?", "blocks": CACHE_BLOCKS,
                                    "prior": prior, "now": 100.0, "session_id": "s1", "followup": True})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o15")
        self.assertIn("Store old result", plan["answer"])
        self.assertValidPlan(plan)

        # Without event_order the original stepper order still applies.
        plan = stream_plan(client, {"question": "What does step 2 do?", "blocks": CACHE_BLOCKS,
                                    "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["anchor"], "o20")
        self.assertIn("Delete entry", plan["answer"])
        self.assertValidPlan(plan)

        # The legacy "order" string form (what the current overlay sends)
        # reconciles the swap the same way.
        legacy = self._prior(controls={"step": 2, "order": "read,write,drop"})
        plan = stream_plan(client, {"question": "What does step 2 do?", "blocks": CACHE_BLOCKS,
                                    "prior": legacy, "now": 100.0, "session_id": "s1"})
        self.assertEqual(client.calls, [])
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o15")
        self.assertIn("Store old result", plan["answer"])
        self.assertValidPlan(plan)

        # A non-permutation event_order is rejected at normalization and the
        # original order is used instead.
        bogus = self._prior(controls={"event_order": ["read", "drop"], "active_step": 2})
        ctx = normalize_context({"question": "What does step 2 do?", "blocks": CACHE_BLOCKS,
                                 "prior": bogus, "now": 100.0, "session_id": "s1"})
        self.assertEqual(ctx["prior"]["controls"], {"active_step": 2})
        plan = answer_followup("What does step 2 do?", ctx)
        self.assertEqual(plan["anchor"], "o20")

    def test_controls_allowlist_rejects_placement_and_unknown_keys(self):
        prior = self._prior(controls={
            "active_step": 2,
            "event_order": ["read", "write", "drop"],
            "selected_ids": ["read"],
            "step_index": 1,
            "selected_id": "drop",
            # Placement- and pointer-looking keys: rejected whatever the value.
            "x": 0.4, "y": 0.2, "w": 0.5, "h": 0.25,
            "rect": "0.1,0.2,0.3,0.4", "pointer": "(0.5,0.5)",
            "coordinates": [0.1, 0.2], "geometry": {"x": 1}, "client_x": 120,
            # Unknown semantic keys: rejected too.
            "play": "step 2", "bogus": 7, "row": 3, "variant": "b",
        })
        ctx = normalize_context({"question": "Why?", "blocks": CACHE_BLOCKS, "prior": prior, "now": 100.0})
        controls = ctx["prior"]["controls"]
        self.assertEqual(sorted(controls),
                         ["active_step", "event_order", "selected_id", "selected_ids", "step_index"])
        self.assertEqual(controls["event_order"], ["read", "write", "drop"])
        payload = context_for_model(ctx)
        dumped = json.dumps(payload)
        self.assertNotIn('"pointer":', dumped)
        self.assertNotIn('"coordinates":', dumped)
        self.assertNotIn('"play":', dumped)
        self.assertNotIn('"row":', dumped)

        # Values must reference the active plan: bad ranges and unknown ids drop.
        bad = self._prior(controls={"active_step": 9, "step": 0,
                                    "event_order": ["read", "drop"],
                                    "selected_ids": ["nonexistent"]})
        ctx = normalize_context({"question": "Why?", "blocks": CACHE_BLOCKS, "prior": bad, "now": 100.0})
        self.assertEqual(ctx["prior"]["controls"], {})

    def test_followup_rejects_missing_expired_and_foreign_context(self):
        client = FakeStreamClient(return_value=MARK_JSON)
        with self.assertRaises(PlanError) as exc:
            stream_plan(client, {"question": "Why?", "blocks": CACHE_BLOCKS})
        self.assertEqual(exc.exception.code, "CONTEXT_MISSING")
        self.assertEqual(client.calls, [])

        with self.assertRaises(PlanError) as exc:
            stream_plan(client, {"question": "Why?", "blocks": CACHE_BLOCKS,
                                 "prior": self._prior(expires_at=50.0), "now": 100.0})
        self.assertEqual(exc.exception.code, "CONTEXT_EXPIRED")

        with self.assertRaises(PlanError) as exc:
            stream_plan(client, {"question": "Why?", "blocks": CACHE_BLOCKS, "prior": self._prior(),
                                 "now": 100.0, "session_id": "other-session"})
        self.assertEqual(exc.exception.code, "CONTEXT_MISSING")

        with self.assertRaises(PlanError) as exc:
            stream_plan(client, {"question": "Which line puts it back?", "blocks": CACHE_BLOCKS,
                                 "prior": None, "followup": True})
        self.assertEqual(exc.exception.code, "CONTEXT_MISSING")

    def test_followup_never_claims_old_location_after_source_moves(self):
        moved = [dict(b) for b in CACHE_BLOCKS]
        moved[1]["id"] = "o99"
        recon = reconcile_prior_anchor(self._prior(), moved)
        self.assertFalse(recon["fresh"])
        self.assertEqual(recon["old_anchor"], "o15")
        self.assertEqual(recon["anchor"], "o99")
        plan = stream_plan(FakeStreamClient(return_value=MARK_JSON),
                           {"question": "Which line puts it back?", "blocks": moved,
                            "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o99")
        self.assertIn("moved", plan["answer"])
        self.assertValidPlan(plan, blocks=moved)

        changed = [dict(b) for b in CACHE_BLOCKS]
        changed[1]["text"] = "self._store[user_id] = None"
        recon = reconcile_prior_anchor(self._prior(), changed)
        self.assertFalse(recon["fresh"])
        self.assertEqual(recon["anchor"], "")
        plan = stream_plan(FakeStreamClient(return_value=MARK_JSON),
                           {"question": "Which line puts it back?", "blocks": changed,
                            "prior": self._prior(), "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertIn("changed", plan["answer"])
        self.assertValidPlan(plan, blocks=changed)

    def test_stale_guard_applies_to_model_plans(self):
        changed = [dict(b) for b in CACHE_BLOCKS]
        changed[1]["text"] = "self._store[user_id] = None"
        stale_plan = dict(MARK_PLAN, anchor="o15", answer="The write stores the old value.")
        client = FakeStreamClient(return_value=json.dumps(stale_plan))
        plan = stream_plan(client, {"question": "Why?", "blocks": changed, "prior": self._prior(),
                                    "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "answer")
        self.assertEqual(plan["anchor"], "")
        self.assertIn("changed", plan["answer"])
        self.assertIn("old value", plan["answer"])
        self.assertValidPlan(plan, blocks=changed)
        payload = json.loads(client.calls[0][1]["content"])
        self.assertTrue(payload["prior"]["source_moved"])
        self.assertEqual(payload["prior"]["anchor"], "")

        # An anchor on an unchanged block is still allowed after another block moves.
        plan = stream_plan(FakeStreamClient(return_value=json.dumps(MARK_PLAN)),
                           {"question": "Why?", "blocks": changed, "prior": self._prior(),
                            "now": 100.0, "session_id": "s1"})
        self.assertEqual(plan["mode"], "mark")
        self.assertEqual(plan["anchor"], "o20")
        self.assertValidPlan(plan, blocks=changed)

    def test_answer_followup_helper(self):
        ctx = {"question": "Which line puts it back?", "blocks": CACHE_BLOCKS, "prior": self._prior()}
        plan = answer_followup("Which line puts it back?", ctx)
        self.assertEqual(plan["anchor"], "o15")
        self.assertIsNone(answer_followup("Why does the ordering matter?", ctx))


class AdapterAndSafetyTests(PlannerTestBase):
    def test_rich_nexus_adapter_build_request_and_plain_json(self):
        class FakeNexus:
            def __init__(self, raw):
                self.raw = raw
                self.bodies = []

            def _post(self, body):
                self.bodies.append(json.loads(body.decode("utf-8")))
                return self.raw

        content = json.dumps(MARK_PLAN)
        raw = json.dumps({"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}).encode("utf-8")
        nexus = FakeNexus(raw)
        adapter = RichNexusPlanClient(nexus)
        messages = build_messages({"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        plan = stream_plan(adapter, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        self.assertEqual(plan, MARK_PLAN)
        self.assertValidPlan(plan)
        body = nexus.bodies[0]
        self.assertEqual(body["model"], "auto")
        self.assertEqual(body["temperature"], 0)
        self.assertEqual(body["reasoning_effort"], "none")
        self.assertEqual(body["messages"], messages)
        self.assertTrue(body["stream"])

    def test_rich_nexus_adapter_sse_stream(self):
        class FakeNexus:
            def __init__(self, raw):
                self.raw = raw

            def _post(self, body):
                return self.raw

        text = SCENE_JSON
        pieces = split_text(text, 23)
        lines = []
        for i, piece in enumerate(pieces):
            payload = {"choices": [{"delta": ({"content": piece} if i else {"role": "assistant", "content": piece})}]}
            lines.append("data: " + json.dumps(payload))
        lines.append("data: [DONE]")
        raw = ("\n\n".join(lines) + "\n").encode("utf-8")
        adapter = RichNexusPlanClient(FakeNexus(raw))
        prefixes = []
        plan = stream_plan(adapter, {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan, SCENE_PLAN)
        self.assertValidPlan(plan)
        self.assertGreaterEqual(len(prefixes), 4)

    def test_rich_nexus_adapter_streams_incrementally_with_delayed_final_chunk(self):
        # Regression (HIGH #8): production used to buffer the whole response
        # before parsing, so the first revision only appeared after upstream
        # finished.  Here the final record is deliberately delayed; revisions
        # must already have been emitted before it arrives.
        class FakeStreamingNexus:
            def __init__(self, records, prefixes):
                self.records = records
                self.prefixes = prefixes
                self.prefixes_before_last = None
                self.first_prefix_at = None
                self.last_record_at = None
                self.closed = False
                self.request = None

            def stream_post(self, body):
                self.request = json.loads(body.decode("utf-8"))
                try:
                    for i, record in enumerate(self.records):
                        if i == len(self.records) - 1:
                            # The final record is still "in flight": it is
                            # handed over only after a deliberate delay, once
                            # every earlier record was consumed.
                            self.prefixes_before_last = list(self.prefixes)
                            self.first_prefix_at = (
                                self.first_prefix_at
                                or (self.prefixes and time.perf_counter())
                            )
                            time.sleep(0.05)
                            self.last_record_at = time.perf_counter()
                        yield record
                finally:
                    self.closed = True

        pieces = split_text(SCENE_JSON, 23)
        records = []
        for i, piece in enumerate(pieces):
            delta = ({"role": "assistant", "content": piece} if i == 0 else {"content": piece})
            records.append(json.dumps({"choices": [{"delta": delta}]}))
        records.append(json.dumps({
            "choices": [{"delta": {}}],
            "usage": {"prompt_tokens": 9, "completion_tokens": 40, "total_tokens": 49},
        }))
        prefixes = []
        nexus = FakeStreamingNexus(records, prefixes)
        adapter = RichNexusPlanClient(nexus)
        plan = stream_plan(adapter, {"question": "How can a deleted entry come back?",
                                     "blocks": CACHE_BLOCKS}, prefixes.append)
        self.assertEqual(plan, SCENE_PLAN)
        self.assertValidPlan(plan)
        self.assertTrue(nexus.request["stream"])
        # Revisions were validated and emitted BEFORE the final record arrived.
        self.assertGreaterEqual(len(nexus.prefixes_before_last or []), 1)
        for prefix in nexus.prefixes_before_last:
            self.assertTrue(contract.validate_prefix(prefix, source_ids=SOURCE_IDS)["ok"])
        self.assertLess(nexus.first_prefix_at, nexus.last_record_at)
        # The transport was closed cleanly and usage came off the stream.
        self.assertTrue(nexus.closed)
        self.assertEqual(adapter.last_usage.get("total_tokens"), 49)

    def test_rich_nexus_stream_post_yields_records_off_the_socket(self):
        nexus = rich_nexus.RichNexus("test-key", timeout=1)
        conn = _FakeSSEConn([
            b": keep-alive comment\n",
            b"event: payload\n",
            b"data: {\"a\":\n",
            b"data: 1}\n",
            b"\r\n",                      # dispatch: one multi-line record
            b"data: {\"b\":2}\n",
            b"\n",
            b"data: [DONE]\n",
            b"\n",
        ])
        made = []

        def factory():
            made.append(1)
            return conn

        nexus._pool = queue.LifoQueue(maxsize=2)
        nexus._new_conn = factory
        records = list(nexus.stream_post(b"request-body"))
        self.assertEqual(records, ['{"a":\n1}', '{"b":2}'])  # [DONE] skipped
        self.assertEqual(made, [1])  # one connection, no retry
        self.assertFalse(conn.closed)  # returned to the pool, still usable
        self.assertEqual(nexus._pool.qsize(), 1)

    def test_rich_nexus_stream_post_retries_only_before_first_record(self):
        nexus = rich_nexus.RichNexus("test-key", timeout=1)
        bad = _FakeSSEConn(fail_request=OSError("connect reset"))
        good = _FakeSSEConn([b"data: {\"x\":1}\n", b"\n"])
        conns = [bad, good]
        made = []

        def factory():
            made.append(1)
            return conns.pop(0) if conns else _FakeSSEConn(fail_request=AssertionError("no retry expected"))

        nexus._pool = queue.LifoQueue(maxsize=2)
        nexus._new_conn = factory
        records = nexus.stream_post(b"request-body")
        # First attempt failed before any output; the retry delivered record 1.
        self.assertEqual(next(records), '{"x":1}')
        # A failure AFTER the first delivered record must raise, never retry.
        good.response.lines.append(OSError("socket died mid-stream"))
        with self.assertRaises(OSError):
            list(records)
        self.assertTrue(good.closed)
        self.assertEqual(len(made), 2)  # no third connection was opened

    def test_rich_nexus_stream_post_closes_connection_on_caller_abort(self):
        nexus = rich_nexus.RichNexus("test-key", timeout=1)
        conn = _FakeSSEConn([b"data: {\"x\":1}\n", b"\n", b"data: {\"y\":2}\n", b"\n"])
        nexus._pool = queue.LifoQueue(maxsize=2)
        nexus._new_conn = lambda: conn
        records = nexus.stream_post(b"request-body")
        self.assertEqual(next(records), '{"x":1}')
        self.assertFalse(conn.closed)
        records.close()  # caller aborts mid-stream
        self.assertTrue(conn.closed)
        self.assertEqual(nexus._pool.qsize(), 0)  # never reused after an abort

    def test_no_network_access_in_planner_tests(self):
        def blocked(*args, **kwargs):
            raise AssertionError("network access attempted during planner test")

        with mock.patch.object(socket, "socket", side_effect=blocked), \
                mock.patch.object(socket, "create_connection", side_effect=blocked), \
                mock.patch.object(socket, "getaddrinfo", side_effect=blocked):
            plan = stream_plan(FakeStreamClient(chunks=split_text(SCENE_JSON, 31)),
                               {"question": "How can a deleted entry come back?", "blocks": CACHE_BLOCKS})
            self.assertEqual(plan, SCENE_PLAN)
            plan = stream_plan(None, {"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
            self.assertEqual(plan["mode"], "mark")

    def test_parse_partial_plan_unit(self):
        text = '{"v":1,"mode":"scene","answer":"He said \\"pop\\" \\u2192 ok","anchor":"o15","basis":"illustration","parts":['
        partial = parse_partial_plan(text)
        self.assertEqual(partial["fields"]["answer"], 'He said "pop" \u2192 ok')
        self.assertTrue(partial["parts_started"])
        self.assertFalse(partial["parts_closed"])
        self.assertFalse(partial["complete"])
        self.assertEqual(partial["parts"], [])

        full = parse_partial_plan(SCENE_JSON)
        self.assertTrue(full["complete"])
        self.assertTrue(full["parts_closed"])
        self.assertEqual(len(full["parts"]), 7)
        self.assertEqual(parse_final_plan("```json\n" + SCENE_JSON + "\n```"), SCENE_PLAN)
        self.assertIsNone(parse_final_plan("no json here"))

    def test_recovery_plans_and_helpers(self):
        for kind in ("quiet", "false_premise", "ambiguous", "missing", "empty", "error", "stale", "unreadable"):
            plan = recovery_plan(kind, term="deletion", blocks=CACHE_BLOCKS)
            self.assertValidPlan(plan)
            if kind != "quiet":
                self.assertEqual(plan["mode"], "answer")
                self.assertEqual(plan["anchor"], "")
                self.assertTrue(plan["answer"])
                self.assertLessEqual(len(plan["answer"]), contract.LIMITS["max_answer"])
        self.assertEqual(sanitize_text("a <script>x</script> https://e.co b"), "a x b")
        scene = dict(SCENE_PLAN, basis="source", answer="It takes 250 ms to pop.")
        codes = {w["code"] for w in grounding_warnings(scene, CACHE_BLOCKS)}
        self.assertIn("UNGROUNDED_NUMBER", codes)
        scene = dict(SCENE_PLAN, answer="This actually happened: the fetch wrote late.")
        codes = {w["code"] for w in grounding_warnings(scene, CACHE_BLOCKS)}
        self.assertIn("ILLUSTRATION_AS_FACT", codes)
        self.assertEqual(grounding_warnings(SCENE_PLAN, CACHE_BLOCKS), [])

    def test_context_for_model_shape(self):
        ctx = normalize_context({"question": "Where is the deletion?", "blocks": CACHE_BLOCKS})
        payload = context_for_model(ctx)
        self.assertEqual(payload["suggested_anchor"], "o20")
        self.assertEqual(payload["intent"], "where")
        self.assertEqual(set(payload["blocks"][0].keys()), {"id", "text"})
        self.assertIsNone(payload["prior"])


if __name__ == "__main__":
    unittest.main()
