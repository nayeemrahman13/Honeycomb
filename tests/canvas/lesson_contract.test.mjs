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

test("sin, cos, sqrt and the pi constant evaluate in radians", () => {
  const res = contract.compileExpr("sin(pi / 2) + cos(pi) + sqrt(2)", {});
  assert.equal(res.ok, true);
  assert.ok(Math.abs(contract.evalExpr(res.ast, {}) - (1 - 1 + Math.SQRT2)) < 1e-9);
  const pi = contract.compileExpr("pi", {});
  assert.equal(pi.ok, true);
  assert.ok(Math.abs(contract.evalExpr(pi.ast, {}) - Math.PI) < 1e-12);
  // Wrong arity and unknown functions are still rejected.
  for (const expr of ["sin(1, 2)", "cos()", "sqrt(1, 2)", "tan(1)"]) {
    const bad = contract.compileExpr(expr, {});
    assert.equal(bad.ok, false, expr);
    assert.equal(bad.errors[0].code, "INVALID_EXPR", expr);
  }
  // Non-finite arguments hide the mark via the safe path, never NaN.
  const over = contract.compileExpr("sin(1000000000000 * x)", { x: true });
  assert.equal(over.ok, true);
  assert.equal(contract.evalExprSafe(over.ast, { x: 1e300 }), null);
  const neg = contract.compileExpr("sqrt(0 - 4)", {});
  assert.equal(neg.ok, true);
  assert.equal(contract.evalExprSafe(neg.ast, {}), null);
  assert.throws(() => contract.evalExpr(neg.ast, {}), /sqrt/);
});

test("the expression capability surface matches the Python twin", () => {
  assert.deepEqual(contract.EXPR_FUNCS, ["abs", "ceil", "cos", "floor", "max", "min", "round", "sin", "sqrt"]);
  assert.deepEqual(contract.EXPR_CONSTS, ["pi"]);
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

/* ====================== compact partition records (shared fixture with Python) ====================== */

test("partition relationship records validate or reject as the shared fixture declares", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(root, "fixtures", "canvas", "lesson", "partition_cases.json"), "utf8"));
  assert.ok(doc.cases.length >= 8, "expected the shared partition cases");
  for (const item of doc.cases) {
    const res = contract.validateLesson(item.lesson, doc.source_ids, doc.verified_crop);
    assert.equal(res.ok, item.expect_ok, item.name + ": " + JSON.stringify(res.errors || []).slice(0, 240));
    if (!item.expect_ok) {
      const codes = (res.errors || []).map((e) => e.code);
      for (const code of item.error_codes || []) {
        assert.ok(codes.includes(code), item.name + " expected " + code + " got " + codes);
      }
    } else {
      // The compact record survives normalization intact.
      const part = res.lesson.beats[0].elements.find((e) => e.t === "partition");
      assert.ok(part, item.name + " lost its partition");
      assert.deepEqual(part.groups.choices, item.lesson.beats[0].elements[0].groups.choices);
    }
  }
});

test("the compact attention flagship validates and carries its control in the opening beat", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention_compact.json"), "utf8"));
  const res = contract.validateLesson(doc.input, doc.source_ids, true);
  assert.equal(res.ok, true, JSON.stringify(res.errors).slice(0, 240));
  const part = res.lesson.beats[0].elements.find((e) => e.t === "partition");
  assert.ok(part, "opening beat owns the relationship");
  assert.equal(part.items, 8);
  assert.deepEqual(part.groups, { param: "kv", start: 2, choices: [2, 8, 1] });
  // A later beat's `when` may read the partition's parameter: it is declared.
  const later = res.lesson.beats[1].elements.find((e) => e.when);
  assert.equal(later.when, "kv == 1");
});

/* ====================== shared expression cases (sin/cos/sqrt + pi) ====================== */

test("expression cases behave as the shared fixture declares (JS parity with Python)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(root, "fixtures", "canvas", "lesson", "expression_cases.json"), "utf8"));
  assert.ok(doc.cases.length >= 18, "expected the shared expression cases");
  for (const item of doc.cases) {
    const params = {};
    (item.params || []).forEach((p) => { params[p] = true; });
    const res = contract.compileExpr(item.expr, params);
    assert.equal(res.ok, item.expect_ok, item.name + ": " + JSON.stringify(res.errors || []).slice(0, 200));
    if (!item.expect_ok) {
      const codes = (res.errors || []).map((e) => e.code);
      assert.ok(codes.includes(item.error_code), item.name + " expected " + item.error_code + " got " + codes);
      continue;
    }
    if ("eval" in item) {
      const value = contract.evalExprSafe(res.ast, item.eval);
      if (item.expect_value === null) {
        assert.equal(value, null, item.name);
      } else {
        assert.ok(typeof value === "number", item.name);
        assert.ok(Math.abs(value - item.expect_value) <= (item.tolerance ?? 1e-9), item.name);
      }
    }
  }
});

/* ====================== shared sequence dim cases ====================== */

test("sequence dim cases behave as the shared fixture declares (JS parity with Python)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(root, "fixtures", "canvas", "lesson", "sequence_cases.json"), "utf8"));
  assert.ok(doc.cases.length >= 8, "expected the shared sequence cases");
  for (const item of doc.cases) {
    const res = contract.validateLesson(item.lesson, doc.source_ids, doc.verified_crop);
    assert.equal(res.ok, item.expect_ok, item.name + ": " + JSON.stringify(res.errors || []).slice(0, 240));
    if (!item.expect_ok) {
      const codes = (res.errors || []).map((e) => e.code);
      for (const code of item.error_codes || []) {
        assert.ok(codes.includes(code), item.name + " expected " + code + " got " + codes);
      }
    } else {
      const seq = res.lesson.beats[0].elements.find((e) => e.t === "sequence");
      assert.ok(seq, item.name + " lost its sequence");
      const raw = item.lesson.beats[0].elements[0];
      if (Array.isArray(raw.dim) && raw.dim.length) {
        assert.deepEqual(seq.dim, raw.dim, item.name + " kept its dim range");
      }
    }
  }
});

/* ====================== the three new demonstrations ====================== */

test("the wave-interference flagship validates with checked amplitudes", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "wave_interference.json"), "utf8"));
  const res = contract.validateLesson(doc.input, doc.source_ids, true);
  assert.equal(res.ok, true, JSON.stringify(res.errors).slice(0, 240));
  const b1 = res.lesson.beats[0];
  const plots = b1.elements.filter((e) => e.t === "plot");
  assert.equal(plots.length, 2, "two equal input waves above their sum");
  assert.deepEqual(plots[0].x, plots[1].x, "identical x scale for inputs and sum");
  assert.deepEqual([plots[0].y.min, plots[0].y.max], [-1.5, 1.5], "fixed input y scale");
  assert.deepEqual([plots[1].y.min, plots[1].y.max], [-2.5, 2.5], "fixed sum y scale");
  const drag = b1.interaction;
  assert.equal(drag.param, "phase");
  assert.deepEqual([drag.min, drag.max, drag.step, drag.start], [0, 0.5, 0.125, 0]);
  const amp = contract.compileExpr(drag.readouts[0].expr, { amp2: true, phase: true });
  assert.equal(amp.ok, true);
  assert.equal(contract.evalExpr(amp.ast, { amp2: 1, phase: 0 }), 2);
  assert.ok(Math.abs(contract.evalExpr(amp.ast, { amp2: 1, phase: 0.25 }) - Math.SQRT2) < 1e-9);
  assert.equal(contract.evalExpr(amp.ast, { amp2: 1, phase: 0.5 }), 0);
  assert.equal(contract.evalExpr(amp.ast, { amp2: 0.5, phase: 0.5 }), 0.5);
  const value = res.lesson.beats.map((b) => b.interaction).find((i) => i && i.param === "amp2");
  assert.deepEqual(value.options.map((o) => o.value), [1, 0.5]);
});

test("the binary-search flagship validates with gated alternatives and numeric choices", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "binary_search_demo.json"), "utf8"));
  const res = contract.validateLesson(doc.input, doc.source_ids, true);
  assert.equal(res.ok, true, JSON.stringify(res.errors).slice(0, 240));
  const b1 = res.lesson.beats[0];
  const seqs = b1.elements.filter((e) => e.t === "sequence");
  assert.ok(seqs.length >= 10, "gated alternatives per target");
  for (const seq of seqs) assert.ok(seq.when.includes("target"), "each alternative reads the target param");
  assert.deepEqual(b1.interaction.options.map((o) => o.value), [14, 2, 9, 20, 5]);
  const cmp = contract.compileExpr(b1.interaction.readouts[0].expr, { target: true });
  assert.equal(cmp.ok, true);
  assert.deepEqual(
    [14, 2, 9, 20, 5].map((t) => contract.evalExpr(cmp.ast, { target: t })),
    [2, 2, 1, 3, 3]
  );
});

test("the dramatic-irony toggle validates: conditional text on the declared mode param", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "english_dramatic_irony.json"), "utf8"));
  const res = contract.validateLesson(doc.input, doc.source_ids, true);
  assert.equal(res.ok, true, JSON.stringify(res.errors).slice(0, 240));
  const b4 = res.lesson.beats.find((b) => b.id === "b4");
  assert.equal(b4.interaction.kind, "value");
  assert.deepEqual(b4.interaction.options.map((o) => o.value), [0, 1]);
  const gated = b4.elements.filter((e) => e.when);
  assert.deepEqual(gated.map((e) => e.when).sort(), ["mode == 0", "mode == 0", "mode == 1", "mode == 1"]);
  // The audience statement carries no gate: retained in both states.
  const aud = b4.elements.find((e) => e.id === "aud");
  assert.equal(aud.when, undefined);
});

/* ====================== rich visuals, pedagogy, and lesson_asset ====================== */

function runSharedLessonFixture(filename, minCases) {
  const doc = JSON.parse(fs.readFileSync(path.join(root, "fixtures", "canvas", "lesson", filename), "utf8"));
  assert.ok(doc.cases.length >= minCases, filename + ": expected at least " + minCases + " cases");
  for (const item of doc.cases) {
    const res = contract.validateLesson(item.lesson, doc.source_ids, doc.verified_crop);
    assert.equal(res.ok, item.expect_ok, filename + " / " + item.name + ": " + JSON.stringify(res.errors || []).slice(0, 240));
    if (!item.expect_ok) {
      const codes = (res.errors || []).map((e) => e.code);
      for (const code of item.error_codes || []) {
        assert.ok(codes.includes(code), filename + " / " + item.name + " expected " + code + " got " + codes);
      }
    }
  }
  return doc;
}

test("exported vocabulary and limits match the Python twin", () => {
  assert.equal(contract.VERSION, 2);
  assert.equal(contract.LIMITS.max_prompt, 160);
  assert.equal(contract.LIMITS.max_prompt_ill, 420);
  assert.equal(contract.ELEMENT_KINDS.length, 16);
  assert.ok(contract.ELEMENT_KINDS.includes("artwork"));
  assert.ok(contract.ELEMENT_KINDS.includes("table"));
  assert.deepEqual(contract.ARTWORK_SHAPE_KINDS, ["path", "polygon", "polyline", "rect", "circle", "ellipse", "line", "text"]);
  assert.deepEqual(contract.ARTWORK_BGS, ["none", "paper", "slate", "sky", "ocean", "earth"]);
  assert.deepEqual(contract.ARTWORK_DASHES, ["solid", "dashed", "dotted"]);
  assert.deepEqual(contract.ARTWORK_ANCHORS, ["start", "middle", "end"]);
  assert.equal(contract.NODE_ICONS.length, 60);
  assert.deepEqual(contract.NODE_ICONS, [...contract.NODE_ICONS].sort());
  assert.ok(contract.NODE_ICONS.includes("bolt"));
  assert.deepEqual(contract.NODE_STYLES, ["editorial", "card", "glyph", "badge"]);
  assert.deepEqual(contract.ILLUSTRATION_STYLES, ["editorial_ink", "watercolor", "cutaway", "chalkboard", "storybook"]);
  assert.deepEqual(contract.ILLUSTRATION_ASPECTS, ["4:3", "16:9", "1:1"]);
  assert.deepEqual(contract.MEMBRANE_STYLES, ["selective", "solid", "open"]);
  assert.equal(contract.STAGE_KINDS.length, 15);
  assert.deepEqual(contract.STAGE_ANCHORS, ["center", "left", "right", "top", "bottom"]);
  assert.deepEqual(contract.STORYBOARD_LAYOUTS, ["split", "strip", "timeline"]);
  assert.deepEqual(contract.STORYBOARD_STATUSES, ["known", "hidden", "revealed", "active", "dim"]);
  assert.deepEqual(contract.DEPTH_TIERS, ["intuition", "mechanism", "formal"]);
});

test("shared illustration and lesson_asset cases match Python parity", () => {
  const doc = runSharedLessonFixture("illustration_cases.json", 10);
  assert.ok(doc.asset_cases.length >= 6);
  for (const item of doc.asset_cases) {
    const res = contract.validateLessonAsset(item.asset);
    assert.equal(res.ok, item.expect_ok, item.name + ": " + JSON.stringify(res.errors || []).slice(0, 240));
    if (!item.expect_ok) {
      const codes = (res.errors || []).map((e) => e.code);
      for (const code of item.error_codes || []) {
        assert.ok(codes.includes(code), item.name + " expected " + code + " got " + codes);
      }
    } else {
      assert.ok(res.asset);
      assert.equal(res.asset.v, 2);
    }
  }
});

test("shared particles cases match Python parity", () => {
  runSharedLessonFixture("particles_cases.json", 6);
});

test("shared stage cases match Python parity", () => {
  runSharedLessonFixture("stage_cases.json", 7);
});

test("shared storyboard cases match Python parity", () => {
  runSharedLessonFixture("storyboard_cases.json", 7);
});

test("shared pedagogy cases match Python parity", () => {
  runSharedLessonFixture("pedagogy_cases.json", 10);
});

test("shared artwork cases match Python parity", () => {
  runSharedLessonFixture("artwork_cases.json", 14);
});

test("plot accepts declared param t even when animate is omitted", () => {
  const lesson = {
    v: 2,
    subject: "Declared t",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "t declared as drag param works without animate.",
      basis: "illustration",
      elements: [{
        t: "plot", id: "p_decl",
        x: { min: 0, max: 6 }, y: { min: -2, max: 2 },
        curves: [{ expr: "sin(x - t)" }],
        fills: [{ between: [0, null], from: "0", to: "t" }],
      }],
      interaction: {
        kind: "drag", id: "dt", prompt: "Move t.", param: "t", min: 0, max: 6, step: 1,
      },
    }],
  };
  const res = contract.validateLesson(lesson, ["o1", "o2"], true);
  assert.equal(res.ok, true, JSON.stringify(res.errors));
});

test("illustration bad flow ref is rejected in prefix mode too", () => {
  const lesson = {
    v: 2,
    subject: "Prefix flow check",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Intra-element flow refs must resolve immediately.",
      basis: "illustration",
      elements: [{
        t: "illustration", id: "ill1", prompt: "Cutaway diagram of a volcano.",
        regions: [{ id: "r1", label: "Magma", x: 0.5, y: 0.8 }],
        flows: [{ from: "r1", to: "vent" }],
      }],
    }],
  };
  const res = contract.validateLessonPrefix(lesson, ["o1", "o2"], true);
  assert.equal(res.ok, false);
  assert.ok(res.errors.map((e) => e.code).includes("UNKNOWN_REF"));
});

test("data URL with trailing newline is rejected", () => {
  const res = contract.validateLessonAsset({
    v: 2, request_id: "r1", lesson_id: "l1", element_id: "ill1",
    data_url: "data:image/png;base64,AAAA\n",
    width: 64, height: 64, elapsed_ms: 0, cached: true,
  });
  assert.equal(res.ok, false);
  assert.ok(res.errors.map((e) => e.code).includes("INVALID_VALUE"));
});

test("table cell limits count Unicode code points like the Python twin", () => {
  const lesson = {
    subject: "Unicode table",
    depth: "simple",
    anchor: "",
    beats: [{
      id: "b1",
      caption: "Read the circled table.",
      basis: "source",
      sources: [],
      elements: [{
        t: "table",
        id: "tbl1",
        title: "Circled table",
        header: ["Metric", "Value"],
        rows: [["😀".repeat(32), "1"]],
      }],
    }],
  };
  const res = contract.validateLesson(lesson, [], true);
  assert.equal(res.ok, true, JSON.stringify(res.errors));
});
