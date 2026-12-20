import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..", "..");
const require = createRequire(import.meta.url);
const contract = require(path.join(root, "lesson_contract.js"));

const fixtureDir = path.join(root, "fixtures", "canvas", "lesson", "contract");
const flagshipDir = path.join(root, "fixtures", "canvas", "lesson", "flagship");

function sourceIds(fixture) {
  return fixture.source_ids || (fixture.sources || []).map((b) => b.id);
}

function runFixture(fixture) {
  const ids = sourceIds(fixture);
  const verified = Boolean(fixture.verified_crop);
  switch (fixture.kind) {
    case "lesson":
      return contract.validateLesson(fixture.input, ids, verified);
    case "lesson_prefix":
      return contract.validateLessonPrefix(fixture.input, ids, verified);
    case "lesson_update":
      return contract.validateLessonUpdate(fixture.input, ids, verified);
    default:
      throw new Error("unknown fixture kind: " + fixture.kind);
  }
}

/* ====================== expression DSL ====================== */

test("compileExpr accepts bounded arithmetic and rejects unknown names", () => {
  const res = contract.compileExpr("min(140 - 2*x, 120) / 2 + 1", { x: true });
  assert.equal(res.ok, true);
  assert.equal(contract.evalExpr(res.ast, { x: 10 }), 61);

  const bad = contract.compileExpr("eval('code')", {});
  assert.equal(bad.ok, false);
  assert.equal(bad.errors[0].code, "INVALID_EXPR");

  const unknown = contract.compileExpr("foo + 1", { bar: true });
  assert.equal(unknown.ok, false);
  assert.equal(unknown.errors[0].code, "UNKNOWN_PARAM");
});

test("evalExprSafe returns null on missing params and division by zero", () => {
  const res = contract.compileExpr("1 / z", { z: true });
  assert.equal(contract.evalExprSafe(res.ast, { z: 0 }), null);
  assert.equal(contract.evalExprSafe(res.ast, {}), null);
});

test("comparisons and logic evaluate to 0/1", () => {
  const res = contract.compileExpr("P >= 80 && Qd <= Qs", { P: true, Qd: true, Qs: true });
  assert.equal(contract.evalExpr(res.ast, { P: 90, Qd: 20, Qs: 30 }), 1);
  assert.equal(contract.evalExpr(res.ast, { P: 70, Qd: 40, Qs: 20 }), 0);
});

/* ====================== path validation ====================== */

test("validatePathD enforces bounds and absolute commands", () => {
  assert.equal(contract.validatePathD("M 77 64 C 77 56 103 56 103 64 Z").ok, true);
  assert.equal(contract.validatePathD("M 0 0 L 500 0").ok, false);
  assert.equal(contract.validatePathD("m 0 0 l 10 10").ok, false);
  assert.equal(contract.validatePathD("L 10 10").ok, false);
});

/* ====================== contract fixtures ====================== */

test("every contract fixture behaves as declared (JS parity with Python)", () => {
  const files = fs.readdirSync(fixtureDir).filter((f) => f.endsWith(".json"));
  assert.ok(files.length > 20, "expected the full fixture suite");
  for (const name of files) {
    const fixture = JSON.parse(fs.readFileSync(path.join(fixtureDir, name), "utf8"));
    const res = runFixture(fixture);
    assert.equal(res.ok, fixture.expect_ok, name + ": " + JSON.stringify(res.errors || []).slice(0, 200));
    if (!fixture.expect_ok && fixture.expect_code) {
      const codes = (res.errors || []).map((e) => e.code);
      assert.ok(codes.includes(fixture.expect_code), name + " expected " + fixture.expect_code + " got " + codes);
    }
  }
});

/* ====================== flagship lessons ====================== */

const FLAGSHIP = [
  "chemistry_hydrogen_bond.json",
  "cs_grouped_query_attention.json",
  "econ_price_ceiling.json",
  "english_dramatic_irony.json",
  "algebra_balance_scale.json",
];

test("all five flagship lessons validate and carry exactly one experiment", () => {
  for (const name of FLAGSHIP) {
    const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, name), "utf8"));
    const res = contract.validateLesson(doc.input, doc.source_ids, true);
    assert.equal(res.ok, true, name + ": " + JSON.stringify(res.errors).slice(0, 200));
    const lesson = res.lesson;
    assert.ok(lesson.beats[0].elements.length > 0, name + ": preview beat must be useful alone");
    const inters = lesson.beats.filter((b) => b.interaction);
    assert.equal(inters.length, 1, name + ": exactly one interaction");
  }
});

test("econ readouts compute the shortage correctly through the DSL", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "econ_price_ceiling.json"), "utf8"));
  const drag = doc.input.beats.find((b) => b.interaction).interaction;
  const evalAt = (p) => {
    const out = {};
    for (const r of drag.readouts) {
      const res = contract.compileExpr(r.expr, { P: true });
      out[r.label] = contract.evalExprSafe(res.ast, { P: p });
    }
    return out;
  };
  assert.equal(evalAt(60)["quantity demanded"], 40);
  assert.equal(evalAt(60)["quantity supplied"], 20);
  assert.equal(evalAt(60)["shortage"], 20);
  assert.equal(evalAt(100)["shortage"], 0); // above equilibrium: not binding
});

/* ====================== update envelope ====================== */

test("final complete update demands a complete lesson; partial accepts prefix", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(fixtureDir, "valid_lesson.json"), "utf8"));
  const lesson = doc.input;
  const ids = doc.source_ids;
  const preview = { v: 2, request_id: "r1", lesson_id: "l1", rev: 1, phase: "preview", final: false, lesson };
  assert.equal(contract.validateLessonUpdate(preview, ids, true).ok, true);
  const complete = { ...preview, rev: 2, phase: "complete", final: true };
  assert.equal(contract.validateLessonUpdate(complete, ids, true).ok, true);
  const broken = JSON.parse(JSON.stringify(lesson));
  delete broken.beats[1].basis;
  const partialFinal = { v: 2, request_id: "r1", lesson_id: "l1", rev: 3, phase: "partial", final: true, lesson: broken };
  assert.equal(contract.validateLessonUpdate(partialFinal, ids, true).ok, true);
  const badFinal = { ...partialFinal, phase: "complete" };
  assert.equal(contract.validateLessonUpdate(badFinal, ids, true).ok, false);
});

/* ====================== prototype-safety parity with Python ====================== */

test("reserved prototype names are rejected like Python (constructor, toString, __proto__)", () => {
  const allowed = { p: true };
  for (const expr of ["constructor(1) > 0", "toString(p)", "hasOwnProperty(p)"]) {
    const res = contract.compileExpr(expr, allowed);
    assert.equal(res.ok, false, expr + " must be rejected as an unknown function");
  }
  for (const expr of ["__proto__ > 0", "constructor", "toString"]) {
    const res = contract.compileExpr(expr, allowed);
    assert.equal(res.ok, false, expr + " must be rejected as an unknown parameter");
    assert.equal(res.errors[0].code, "UNKNOWN_PARAM", expr);
  }
  // Evaluation also uses own-property lookups: a prototype member is never a
  // parameter value.
  const ast = contract.compileExpr("constructor", null).ast;
  assert.throws(() => contract.evalExpr(ast, {}));
  assert.equal(contract.evalExprSafe(ast, {}), null);
  assert.equal(contract.evalExprSafe(contract.compileExpr("p + 1", allowed).ast, { p: 2 }), 3);
});
