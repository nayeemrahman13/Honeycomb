"""Tests for the versioned Intelligent Canvas contract.

Runs every fixture in fixtures/canvas/contract against canvas_contract.py and
against canvas_contract.js (via one Node subprocess), and requires both
implementations to agree on accept/reject, error codes, and normalized output.
"""

import json
import os
import shutil
import subprocess
import unittest

import canvas_contract as c

ROOT = os.path.dirname(os.path.abspath(__file__))
FIXTURE_DIR = os.path.join(ROOT, "fixtures", "canvas", "contract")
CONTRACT_JS = os.path.join(ROOT, "canvas_contract.js")

NODE_RUNNER = r"""
const fs = require('fs');
const contract = require(process.argv[1]);
function sourceIds(f) {
  if (Object.prototype.hasOwnProperty.call(f, 'source_ids')) return f.source_ids;
  if (f.sources) return f.sources.map(function (b) { return b.id; });
  return null;
}
function run(f) {
  const ids = sourceIds(f);
  const verified = !!f.verified_crop;
  if (f.kind === 'plan') return contract.validatePlan(f.input, ids, verified);
  if (f.kind === 'prefix') return contract.validatePrefix(f.input, ids, verified);
  if (f.kind === 'scene_update') return contract.validateSceneUpdate(f.input, ids, verified);
  if (f.kind === 'source_blocks') return contract.validateSourceBlocks(f.input);
  if (f.kind === 'crop') {
    try {
      return { ok: true, screen: contract.cropToScreen(f.input.crop, f.input.local) };
    } catch (e) {
      return { ok: false, errors: [{ code: 'INVALID_CROP', path: '$', message: e.message }] };
    }
  }
  throw new Error('unknown fixture kind: ' + f.kind);
}
const fixtures = JSON.parse(fs.readFileSync(0, 'utf8'));
const results = fixtures.map(function (f) { return { name: f.name, result: run(f) }; });
process.stdout.write(JSON.stringify({
  results: results,
  errorCodes: contract.ERROR_CODES.slice().sort(),
  operations: Object.keys(contract.OPERATIONS).sort(),
  operationsDetail: contract.OPERATIONS,
  version: contract.VERSION,
  limits: contract.LIMITS
}));
"""


def load_fixtures():
    names = sorted(n for n in os.listdir(FIXTURE_DIR) if n.endswith(".json"))
    fixtures = []
    for name in names:
        with open(os.path.join(FIXTURE_DIR, name), "r", encoding="utf-8") as fh:
            fixture = json.load(fh)
        if fixture.get("name") + ".json" != name:
            raise AssertionError("fixture name mismatch: %s" % name)
        fixtures.append(fixture)
    return fixtures


def fixture_source_ids(fixture):
    if "source_ids" in fixture:
        return fixture["source_ids"]
    if "sources" in fixture:
        return [block["id"] for block in fixture["sources"]]
    return None


def run_python(fixture):
    kind = fixture["kind"]
    ids = fixture_source_ids(fixture)
    verified = bool(fixture.get("verified_crop", False))
    if kind == "plan":
        return c.validate_plan(fixture["input"], ids, verified)
    if kind == "prefix":
        return c.validate_prefix(fixture["input"], ids, verified)
    if kind == "scene_update":
        return c.validate_scene_update(fixture["input"], ids, verified)
    if kind == "source_blocks":
        return c.validate_source_blocks(fixture["input"])
    if kind == "crop":
        try:
            return {"ok": True, "screen": c.crop_to_screen(fixture["input"]["crop"], fixture["input"]["local"])}
        except ValueError as exc:
            return {"ok": False, "errors": [{"code": "INVALID_CROP", "path": "$", "message": str(exc)}]}
    raise AssertionError("unknown fixture kind: %s" % kind)


def comparable(result):
    out = {"ok": result["ok"]}
    if not result["ok"]:
        out["codes"] = [e["code"] for e in result["errors"]]
    for key in ("complete", "pending_refs", "plan", "blocks", "screen", "update"):
        if key in result:
            out[key] = result[key]
    return out


class ContractFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = load_fixtures()
        cls.by_name = {f["name"]: f for f in cls.fixtures}

    def test_fixtures_present(self):
        self.assertGreaterEqual(len(self.fixtures), 35)
        for required in (
            "valid_scene",
            "valid_prefix",
            "valid_mark",
            "valid_quiet",
            "valid_scene_update_initial",
            "valid_scene_update_final",
            "reject_forward_ref",
            "reject_extra_field",
            "reject_unknown_op",
            "reject_effect_on_lane",
            "reject_unresolved_source",
            "reject_too_many_parts",
        ):
            self.assertIn(required, self.by_name)

    def assert_fixture_result(self, fixture, result):
        expect = fixture["expect"]
        self.assertEqual(result["ok"], expect["ok"], fixture["name"])
        if not expect["ok"]:
            self.assertEqual([e["code"] for e in result["errors"]], expect["codes"], fixture["name"])
            for error in result["errors"]:
                self.assertIn(error["code"], c.ERROR_CODES)
                self.assertTrue(error["message"], fixture["name"])
        else:
            self.assertEqual(result.get("errors", []), [], fixture["name"])
            for key in ("complete", "pending_refs", "plan", "blocks", "screen", "update"):
                if key in expect:
                    self.assertEqual(result[key], expect[key], "%s.%s" % (fixture["name"], key))

    def test_python_matches_every_fixture(self):
        for fixture in self.fixtures:
            with self.subTest(fixture=fixture["name"]):
                self.assert_fixture_result(fixture, run_python(fixture))

    def test_node_matches_python_on_every_fixture(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        payload = json.dumps(self.fixtures)
        proc = subprocess.run(
            [node, "-e", NODE_RUNNER, CONTRACT_JS],
            input=payload,
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_out = json.loads(proc.stdout)
        js_by_name = {item["name"]: item["result"] for item in js_out["results"]}
        self.assertEqual(sorted(js_by_name), sorted(self.by_name))
        for fixture in self.fixtures:
            with self.subTest(fixture=fixture["name"]):
                py_result = run_python(fixture)
                js_result = js_by_name[fixture["name"]]
                self.assert_fixture_result(fixture, js_result)
                self.assertEqual(comparable(js_result), comparable(py_result), fixture["name"])
                if not py_result["ok"]:
                    self.assertEqual(
                        [(e["code"], e["path"], e["message"]) for e in js_result["errors"]],
                        [(e["code"], e["path"], e["message"]) for e in py_result["errors"]],
                        fixture["name"],
                    )

    def test_node_exports_match_python_contract(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is not installed")
        proc = subprocess.run(
            [node, "-e", NODE_RUNNER, CONTRACT_JS],
            input="[]",
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        js_out = json.loads(proc.stdout)
        self.assertEqual(js_out["version"], c.VERSION)
        self.assertEqual(js_out["limits"], c.LIMITS)
        self.assertEqual(js_out["errorCodes"], sorted(c.ERROR_CODES))
        self.assertEqual(js_out["operations"], sorted(c.OPERATIONS))
        self.assertEqual(js_out["operationsDetail"], c.OPERATIONS)


class MatrixOwnershipTests(unittest.TestCase):
    """Matrix row-group ownership: matrix owns the row group, mask/select are
    its annotations (see the module docstring in canvas_contract.py)."""

    NODES = [
        {"id": "t1", "op": "node", "label": "Token 1"},
        {"id": "t2", "op": "node", "label": "Token 2"},
        {"id": "t3", "op": "node", "label": "Token 3"},
        {"id": "x", "op": "node", "label": "Outside"},
    ]
    MATRIX = {"id": "grid", "op": "matrix", "label": "Causal attention", "refs": ["t1", "t2", "t3"]}
    MASK = {"id": "msk", "op": "mask", "label": "Future columns unavailable", "refs": ["t2", "t3"]}
    ROW = {"id": "row", "op": "select", "label": "Change row", "refs": ["t2"]}

    def _plan(self, *extra):
        return {
            "v": 1,
            "mode": "scene",
            "answer": "Token 3 cannot see token 4.",
            "anchor": "o1",
            "basis": "source",
            "parts": [dict(p) for p in self.NODES] + [dict(p) for p in extra],
        }

    def test_orphan_mask_rejected(self):
        # A mask with no owning matrix passes refs checks but is an orphan:
        # complete plans must reject it at the contract layer.
        result = c.validate_plan(self._plan(self.MASK))
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_REFS"])
        self.assertEqual(result["errors"][0]["path"], "parts[4].refs")
        self.assertIn("must belong to a matrix", result["errors"][0]["message"])
        self.assertIn("msk", result["errors"][0]["message"])

    def test_mask_with_labels_outside_every_matrix_rejected(self):
        mask = {"id": "msk", "op": "mask", "label": "Mixed", "refs": ["t1", "x"]}
        result = c.validate_plan(self._plan(self.MATRIX, mask))
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_REFS"])

    def test_matrix_with_annotations_accepted(self):
        result = c.validate_plan(self._plan(self.MATRIX, self.MASK, self.ROW))
        self.assertTrue(result["ok"], result["errors"])
        self.assertTrue(result["complete"])
        ops = [p["op"] for p in result["plan"]["parts"]]
        self.assertEqual(ops[-3:], ["matrix", "mask", "select"])

    def test_highlight_select_without_matrix_accepted(self):
        # A select that references no matrix labels is a standalone highlight
        # and needs no owning matrix.
        result = c.validate_plan(self._plan({"id": "hl", "op": "select", "label": "Look here", "refs": ["x"]}))
        self.assertTrue(result["ok"], result["errors"])

    def test_partial_select_rejected(self):
        # Some refs label a matrix, others do not: ambiguous ownership.
        partial = {"id": "mix", "op": "select", "label": "Mixed", "refs": ["t1", "x"]}
        result = c.validate_plan(self._plan(self.MATRIX, partial))
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_REFS"])
        self.assertIn("partially overlaps", result["errors"][0]["message"])

    def test_select_across_two_matrices_rejected(self):
        grid_b = {"id": "grid_b", "op": "matrix", "label": "Other", "refs": ["t3", "x"]}
        spread = {"id": "spread", "op": "select", "label": "Two grids", "refs": ["t2", "x"]}
        result = c.validate_plan(self._plan(self.MATRIX, grid_b, spread))
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_REFS"])

    def test_prefix_defers_orphan_mask_to_final_plan(self):
        # The owning matrix may stream after its annotations: a prefix keeps
        # the orphan mask pending, the final plan rejects it.
        prefix = {"v": 1, "mode": "scene", "answer": "No.", "anchor": "o1", "basis": "source",
                  "parts": [dict(p) for p in self.NODES] + [dict(self.MASK)]}
        result = c.validate_prefix(prefix)
        self.assertTrue(result["ok"], result["errors"])

    def test_final_scene_update_rejects_orphan_mask(self):
        def update(final):
            return {
                "v": 1,
                "request_id": "r1",
                "scene_id": "s1",
                "rev": 2,
                "final": final,
                "plan": self._plan(self.MASK),
                "variants": [],
            }

        result = c.validate_scene_update(update(True))
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_REFS"])
        self.assertEqual(result["errors"][0]["path"], "plan.parts[4].refs")
        # Non-final frames stream the same plan without rejecting it.
        self.assertTrue(c.validate_scene_update(update(False))["ok"])


class ContractApiTest(unittest.TestCase):
    def test_registry_arities_and_effects(self):
        self.assertEqual(
            sorted(c.OPERATIONS),
            ["edge", "event", "lane", "mask", "matrix", "node", "select", "stepper", "swap"],
        )
        self.assertEqual(c.OPERATIONS["lane"]["arity"], [0, 0])
        self.assertEqual(c.OPERATIONS["event"]["ref_op"], "lane")
        self.assertEqual(c.OPERATIONS["event"]["effects"], ["none", "observe", "clear", "put_observed", "put_new"])
        self.assertEqual(c.OPERATIONS["stepper"]["ref_op"], "event")
        self.assertEqual(c.OPERATIONS["swap"]["arity"], [2, 2])
        self.assertTrue(c.OPERATIONS["swap"]["distinct_refs"])
        for op in ("node",):
            self.assertEqual(c.OPERATIONS[op]["arity"], [0, 0])
        for op in ("edge",):
            self.assertEqual(c.OPERATIONS[op]["ref_op"], "node")
        for op in ("matrix", "mask", "select"):
            self.assertEqual(c.OPERATIONS[op]["ref_op"], "node")
        for op, spec in c.OPERATIONS.items():
            if op != "event":
                self.assertEqual(spec["effects"], ["none"])
        self.assertEqual(c.OP_REGISTRY, c.OPERATIONS)

    def test_limits(self):
        self.assertEqual(c.LIMITS["max_parts"], 24)
        self.assertEqual(c.LIMITS["max_answer"], 160)
        self.assertEqual(c.LIMITS["max_label"], 48)
        self.assertEqual(c.LIMITS["max_refs"], 8)
        self.assertEqual(c.LIMITS["max_sources"], 8)

    def test_crop_to_screen_example(self):
        screen = c.crop_to_screen({"x": 0.2, "y": 0.3, "w": 0.4, "h": 0.5}, {"x": 0.25, "y": 0.2, "w": 0.5, "h": 0.1})
        self.assertEqual(screen, {"x": 0.3, "y": 0.4, "w": 0.2, "h": 0.05})
        with self.assertRaises(ValueError):
            c.crop_to_screen({"x": 0.2, "y": 0.3, "w": float("nan"), "h": 0.5}, {"x": 0, "y": 0, "w": 1, "h": 1})

    def test_source_blocks_reject_non_finite_and_bad_types(self):
        result = c.validate_source_blocks([
            {"id": "o1", "text": "a", "x": float("inf"), "y": 0.1, "w": 0.1, "h": 0.1},
        ])
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_VALUE"])
        result = c.validate_source_blocks([
            {"id": "o1", "text": 5, "x": "0.1", "y": 0.1, "w": 0.1, "h": 0.1},
        ])
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_TYPE", "INVALID_TYPE"])
        result = c.validate_source_blocks([{"id": "selection", "text": "a", "x": 0.1, "y": 0.1, "w": 0.1, "h": 0.1}])
        self.assertEqual([e["code"] for e in result["errors"]], ["INVALID_ID"])

    def test_plan_defaults_filled(self):
        plan = {
            "v": 1,
            "mode": "scene",
            "answer": "A short answer.",
            "anchor": "o15",
            "basis": "illustration",
            "parts": [{"id": "l", "op": "lane"}, {"id": "e", "op": "event", "refs": ["l"]}],
        }
        result = c.validate_plan(plan)
        self.assertTrue(result["ok"])
        self.assertTrue(result["complete"])
        self.assertEqual(result["plan"]["parts"][0], {"id": "l", "op": "lane", "effect": "none", "label": "", "refs": [], "sources": []})
        self.assertEqual(result["plan"]["parts"][1]["effect"], "none")

    def test_prefix_validates_fields_and_reports_pending_refs(self):
        prefix = {"v": 1, "mode": "scene", "anchor": "o15", "parts": [{"id": "play", "op": "stepper", "refs": ["drop"]}]}
        result = c.validate_prefix(prefix)
        self.assertTrue(result["ok"])
        self.assertFalse(result["complete"])
        self.assertEqual(result["pending_refs"], [{"part": "play", "index": 0, "ref": "drop"}])
        bad = c.validate_prefix({"v": 1, "mode": "mark", "anchor": ""})
        self.assertFalse(bad["ok"])
        self.assertEqual([e["code"] for e in bad["errors"]], ["ANCHOR_REQUIRED"])

    def test_selection_anchor_requires_verified_crop(self):
        plan = {"v": 1, "mode": "scene", "answer": "x", "anchor": "selection", "basis": "illustration", "parts": []}
        self.assertEqual([e["code"] for e in c.validate_plan(plan)["errors"]], ["ANCHOR_NOT_VERIFIED"])
        self.assertTrue(c.validate_plan(plan, verified_crop=True)["ok"])

    def test_scene_update_final_requires_complete_plan(self):
        update = {
            "v": 1,
            "request_id": "r1",
            "scene_id": "s1",
            "rev": 2,
            "final": True,
            "plan": {"v": 1, "mode": "scene", "answer": "x", "anchor": "o15", "basis": "illustration"},
            "variants": [],
        }
        result = c.validate_scene_update(update)
        self.assertFalse(result["ok"])
        self.assertEqual([e["code"] for e in result["errors"]], ["MISSING_FIELD"])
        self.assertEqual(result["errors"][0]["path"], "plan.parts")
        update["final"] = False
        self.assertTrue(c.validate_scene_update(update)["ok"])

    def test_error_codes_are_sorted_and_unique(self):
        self.assertEqual(c.ERROR_CODES, sorted(set(c.ERROR_CODES)))


if __name__ == "__main__":
    unittest.main()
