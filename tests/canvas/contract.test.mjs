import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..", "..");
const require = createRequire(import.meta.url);
const contract = require(path.join(root, "canvas_contract.js"));
const fixtureDir = path.join(root, "fixtures", "canvas", "contract");

function sourceIds(fixture) {
  if (Object.prototype.hasOwnProperty.call(fixture, "source_ids")) return fixture.source_ids;
  if (fixture.sources) return fixture.sources.map((block) => block.id);
  return null;
}

function runFixture(fixture) {
  const ids = sourceIds(fixture);
  const verified = Boolean(fixture.verified_crop);
  switch (fixture.kind) {
    case "plan":
      return contract.validatePlan(fixture.input, ids, verified);
    case "prefix":
      return contract.validatePrefix(fixture.input, ids, verified);
    case "scene_update":
      return contract.validateSceneUpdate(fixture.input, ids, verified);
    case "source_blocks":
      return contract.validateSourceBlocks(fixture.input);
    case "crop":
      try {
        return { ok: true, screen: contract.cropToScreen(fixture.input.crop, fixture.input.local) };
      } catch (e) {
        return { ok: false, errors: [{ code: "INVALID_CROP", path: "$", message: e.message }] };
      }
    default:
      throw new Error("unknown fixture kind: " + fixture.kind);
  }
}

const fixtureFiles = fs
  .readdirSync(fixtureDir)
  .filter((name) => name.endsWith(".json"))
  .sort();
const fixtures = fixtureFiles.map((name) => {
  const fixture = JSON.parse(fs.readFileSync(path.join(fixtureDir, name), "utf8"));
  assert.equal(fixture.name + ".json", name);
  return fixture;
});

test("fixture set covers valid and rejected cases", () => {
  const names = new Set(fixtures.map((f) => f.name));
  assert.ok(fixtures.length >= 35);
  for (const required of [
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
  ]) {
    assert.ok(names.has(required), "missing fixture " + required);
  }
});

for (const fixture of fixtures) {
  test("fixture " + fixture.name, () => {
    const result = runFixture(fixture);
    const expect = fixture.expect;
    assert.equal(result.ok, expect.ok);
    if (!expect.ok) {
      assert.deepEqual(
        result.errors.map((e) => e.code),
        expect.codes
      );
      for (const error of result.errors) {
        assert.ok(contract.ERROR_CODES.includes(error.code));
        assert.ok(error.message.length > 0);
      }
    } else {
      assert.deepEqual(result.errors ?? [], []);
      for (const key of ["complete", "pending_refs", "plan", "blocks", "screen", "update"]) {
        if (Object.prototype.hasOwnProperty.call(expect, key)) {
          assert.deepEqual(result[key], expect[key], fixture.name + "." + key);
        }
      }
    }
  });
}

test("script tag exposes globalThis.HoneycombContract", () => {
  const source = fs.readFileSync(path.join(root, "canvas_contract.js"), "utf8");
  const sandbox = {};
  vm.runInNewContext(source, sandbox, { filename: "canvas_contract.js" });
  assert.ok(sandbox.HoneycombContract);
  assert.equal(typeof sandbox.HoneycombContract.validatePlan, "function");
  assert.equal(typeof sandbox.HoneycombContract.validatePrefix, "function");
  assert.equal(typeof sandbox.HoneycombContract.validateSceneUpdate, "function");
  assert.equal(typeof sandbox.HoneycombContract.validateSourceBlocks, "function");
  assert.equal(typeof sandbox.HoneycombContract.cropToScreen, "function");
  assert.equal(sandbox.HoneycombContract.VERSION, 1);
  const result = sandbox.HoneycombContract.validatePlan({
    v: 1,
    mode: "quiet",
    answer: "",
    anchor: "",
    basis: "inference",
    parts: [],
  });
  assert.equal(result.ok, true);
});

test("camelCase and snake_case aliases are identical", () => {
  for (const name of [
    "validatePlan",
    "validatePrefix",
    "validateSceneUpdate",
    "validateSourceBlocks",
    "cropToScreen",
  ]) {
    const snake = name.replace(/[A-Z]/g, (c) => "_" + c.toLowerCase());
    assert.equal(contract[snake], contract[name]);
  }
  assert.equal(contract.OP_REGISTRY, contract.OPERATIONS);
});

test("registry arities and effects", () => {
  assert.deepEqual(Object.keys(contract.OPERATIONS).sort(), [
    "edge",
    "event",
    "lane",
    "mask",
    "matrix",
    "node",
    "select",
    "stepper",
    "swap",
  ]);
  assert.deepEqual(contract.OPERATIONS.lane.arity, [0, 0]);
  assert.equal(contract.OPERATIONS.event.ref_op, "lane");
  assert.deepEqual(contract.OPERATIONS.event.effects, [
    "none",
    "observe",
    "clear",
    "put_observed",
    "put_new",
  ]);
  assert.equal(contract.OPERATIONS.stepper.ref_op, "event");
  assert.deepEqual(contract.OPERATIONS.swap.arity, [2, 2]);
  assert.equal(contract.OPERATIONS.swap.distinct_refs, true);
  assert.deepEqual(contract.OPERATIONS.node.arity, [0, 0]);
  assert.equal(contract.OPERATIONS.edge.ref_op, "node");
  for (const op of ["matrix", "mask", "select"]) {
    assert.equal(contract.OPERATIONS[op].ref_op, "node");
  }
  for (const [op, spec] of Object.entries(contract.OPERATIONS)) {
    if (op !== "event") assert.deepEqual(spec.effects, ["none"]);
  }
  assert.equal(contract.LIMITS.max_parts, 24);
  assert.equal(contract.LIMITS.max_answer, 160);
  assert.equal(contract.LIMITS.max_label, 48);
  assert.equal(contract.LIMITS.max_refs, 8);
});

test("cropToScreen matches the plan example", () => {
  assert.deepEqual(
    contract.cropToScreen({ x: 0.2, y: 0.3, w: 0.4, h: 0.5 }, { x: 0.25, y: 0.2, w: 0.5, h: 0.1 }),
    { x: 0.3, y: 0.4, w: 0.2, h: 0.05 }
  );
  assert.throws(() => contract.cropToScreen({ x: NaN, y: 0.3, w: 0.4, h: 0.5 }, { x: 0, y: 0, w: 1, h: 1 }));
});

test("plan defaults are filled in normalized output", () => {
  const result = contract.validatePlan({
    v: 1,
    mode: "scene",
    answer: "A short answer.",
    anchor: "o15",
    basis: "illustration",
    parts: [{ id: "l", op: "lane" }, { id: "e", op: "event", refs: ["l"] }],
  });
  assert.equal(result.ok, true);
  assert.equal(result.complete, true);
  assert.deepEqual(result.plan.parts[0], {
    id: "l",
    op: "lane",
    effect: "none",
    label: "",
    refs: [],
    sources: [],
  });
  assert.equal(result.plan.parts[1].effect, "none");
});

test("prefix validates completed fields and reports pending references", () => {
  const result = contract.validatePrefix({
    v: 1,
    mode: "scene",
    anchor: "o15",
    parts: [{ id: "play", op: "stepper", refs: ["drop"] }],
  });
  assert.equal(result.ok, true);
  assert.equal(result.complete, false);
  assert.deepEqual(result.pending_refs, [{ part: "play", index: 0, ref: "drop" }]);
  const bad = contract.validatePrefix({ v: 1, mode: "mark", anchor: "" });
  assert.equal(bad.ok, false);
  assert.deepEqual(
    bad.errors.map((e) => e.code),
    ["ANCHOR_REQUIRED"]
  );
});

test("selection anchor requires a verified crop", () => {
  const plan = {
    v: 1,
    mode: "scene",
    answer: "x",
    anchor: "selection",
    basis: "illustration",
    parts: [],
  };
  assert.deepEqual(
    contract.validatePlan(plan).errors.map((e) => e.code),
    ["ANCHOR_NOT_VERIFIED"]
  );
  assert.equal(contract.validatePlan(plan, null, true).ok, true);
});

test("final scene_update requires a complete plan", () => {
  const update = {
    v: 1,
    request_id: "r1",
    scene_id: "s1",
    rev: 2,
    final: true,
    plan: { v: 1, mode: "scene", answer: "x", anchor: "o15", basis: "illustration" },
    variants: [],
  };
  const result = contract.validateSceneUpdate(update);
  assert.equal(result.ok, false);
  assert.deepEqual(
    result.errors.map((e) => e.code),
    ["MISSING_FIELD"]
  );
  assert.equal(result.errors[0].path, "plan.parts");
  update.final = false;
  assert.equal(contract.validateSceneUpdate(update).ok, true);
});

test("matrix ownership: orphan mask rejected with INVALID_REFS", () => {
  const plan = {
    v: 1,
    mode: "scene",
    answer: "Token 3 cannot see token 4.",
    anchor: "o1",
    basis: "source",
    parts: [
      { id: "t1", op: "node", label: "Token 1" },
      { id: "t2", op: "node", label: "Token 2" },
      { id: "t3", op: "node", label: "Token 3" },
      { id: "x", op: "node", label: "Outside" },
      { id: "msk", op: "mask", label: "Future columns unavailable", refs: ["t2", "t3"] },
    ],
  };
  const result = contract.validatePlan(plan);
  assert.equal(result.ok, false);
  assert.deepEqual(
    result.errors.map((e) => e.code),
    ["INVALID_REFS"]
  );
  assert.equal(result.errors[0].path, "parts[4].refs");
  assert.equal(
    result.errors[0].message,
    "mask msk must belong to a matrix: refs must label its rows and columns"
  );
});

test("matrix ownership: partial select rejected with INVALID_REFS", () => {
  const plan = {
    v: 1,
    mode: "scene",
    answer: "Token 3 cannot see token 4.",
    anchor: "o1",
    basis: "source",
    parts: [
      { id: "t1", op: "node", label: "Token 1" },
      { id: "t2", op: "node", label: "Token 2" },
      { id: "t3", op: "node", label: "Token 3" },
      { id: "x", op: "node", label: "Outside" },
      { id: "grid", op: "matrix", label: "Causal attention", refs: ["t1", "t2", "t3"] },
      { id: "mix", op: "select", label: "Mixed", refs: ["t1", "x"] },
    ],
  };
  const result = contract.validatePlan(plan);
  assert.equal(result.ok, false);
  assert.deepEqual(
    result.errors.map((e) => e.code),
    ["INVALID_REFS"]
  );
  assert.equal(result.errors[0].path, "parts[5].refs");
  assert.equal(
    result.errors[0].message,
    "select mix partially overlaps matrix labels: refs must all label one matrix or none"
  );
});

test("matrix ownership: matrix with mask and row-select annotations accepted", () => {
  const result = contract.validatePlan({
    v: 1,
    mode: "scene",
    answer: "Token 3 cannot see token 4.",
    anchor: "o1",
    basis: "source",
    parts: [
      { id: "t1", op: "node", label: "Token 1" },
      { id: "t2", op: "node", label: "Token 2" },
      { id: "t3", op: "node", label: "Token 3" },
      { id: "x", op: "node", label: "Outside" },
      { id: "grid", op: "matrix", label: "Causal attention", refs: ["t1", "t2", "t3"] },
      { id: "msk", op: "mask", label: "Future columns unavailable", refs: ["t2", "t3"] },
      { id: "row", op: "select", label: "Change row", refs: ["t2"] },
    ],
  });
  assert.equal(result.ok, true, JSON.stringify(result.errors));
  assert.equal(result.complete, true);
  const ops = result.plan.parts.map((p) => p.op);
  assert.deepEqual(ops.slice(-3), ["matrix", "mask", "select"]);
});

test("matrix ownership: standalone highlight select needs no matrix", () => {
  const result = contract.validatePlan({
    v: 1,
    mode: "scene",
    answer: "Look at the far token.",
    anchor: "o1",
    basis: "source",
    parts: [
      { id: "t1", op: "node", label: "Token 1" },
      { id: "t2", op: "node", label: "Token 2" },
      { id: "t3", op: "node", label: "Token 3" },
      { id: "x", op: "node", label: "Outside" },
      { id: "grid", op: "matrix", label: "Causal attention", refs: ["t1", "t2", "t3"] },
      { id: "hl", op: "select", label: "Look here", refs: ["x"] },
    ],
  });
  assert.equal(result.ok, true, JSON.stringify(result.errors));
});

test("matrix ownership: prefix defers the orphan check to final validation", () => {
  const parts = [
    { id: "t1", op: "node", label: "Token 1" },
    { id: "t2", op: "node", label: "Token 2" },
    { id: "t3", op: "node", label: "Token 3" },
    { id: "x", op: "node", label: "Outside" },
    { id: "msk", op: "mask", label: "Future columns unavailable", refs: ["t2", "t3"] },
  ];
  // Prefix: the owning matrix may stream later, so the mask stays accepted.
  const prefix = contract.validatePrefix({
    v: 1,
    mode: "scene",
    answer: "No.",
    anchor: "o1",
    basis: "source",
    parts,
  });
  assert.equal(prefix.ok, true, JSON.stringify(prefix.errors));
  assert.deepEqual(prefix.pending_refs, []);
  // The same parts in a complete plan are rejected.
  const full = contract.validatePlan({
    v: 1,
    mode: "scene",
    answer: "No.",
    anchor: "o1",
    basis: "source",
    parts,
  });
  assert.equal(full.ok, false);
  // A non-final scene update streams the plan without rejecting it...
  const nonFinal = contract.validateSceneUpdate({
    v: 1,
    request_id: "r1",
    scene_id: "s1",
    rev: 1,
    final: false,
    plan: {
      v: 1,
      mode: "scene",
      answer: "No.",
      anchor: "o1",
      basis: "source",
      parts,
    },
    variants: [],
  });
  assert.equal(nonFinal.ok, true, JSON.stringify(nonFinal.errors));
  // ...but the final frame rejects the orphan mask.
  const finalFrame = contract.validateSceneUpdate({
    v: 1,
    request_id: "r1",
    scene_id: "s1",
    rev: 2,
    final: true,
    plan: {
      v: 1,
      mode: "scene",
      answer: "No.",
      anchor: "o1",
      basis: "source",
      parts,
    },
    variants: [],
  });
  assert.equal(finalFrame.ok, false);
  assert.equal(finalFrame.errors[0].code, "INVALID_REFS");
  assert.equal(finalFrame.errors[0].path, "plan.parts[4].refs");
});

test("error codes are sorted and unique", () => {
  const sorted = [...new Set(contract.ERROR_CODES)].sort();
  assert.deepEqual(contract.ERROR_CODES, sorted);
});
