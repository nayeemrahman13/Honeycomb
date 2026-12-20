import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..", "..");
const require = createRequire(import.meta.url);
const runtime = require(path.join(root, "canvas_runtime.js"));

const fixtureDir = path.join(root, "fixtures", "canvas", "contract");
const finalFixture = JSON.parse(
  fs.readFileSync(path.join(fixtureDir, "valid_scene_update_final.json"), "utf8")
);
const initialFixture = JSON.parse(
  fs.readFileSync(path.join(fixtureDir, "valid_scene_update_initial.json"), "utf8")
);
const SOURCE_IDS = finalFixture.sources.map((b) => b.id);
const BASE_PLAN = finalFixture.input.plan;

const SVG_WIDE =
  '<svg xmlns="http://www.w3.org/2000/svg" width="640" height="240" viewBox="0 0 640 240" data-layout="wide" data-mode="scene">' +
  "<title>Cache race</title>" +
  "<defs><marker id=\"s1-arrow\"><path d=\"M0 0L4 2L0 4Z\"/></marker></defs>" +
  '<g data-part-id="read" data-sources="o14"><rect x="10" y="10" width="80" height="24" fill="url(#s1-hatch)" marker-end="url(#s1-arrow)"/></g>' +
  '<g data-part-id="drop" data-sources="o20"><rect x="10" y="60" width="80" height="24"/></g>' +
  '<g data-part-id="write" data-sources="o15"><rect x="10" y="110" width="80" height="24"/></g>' +
  "</svg>";

const SVG_COMPACT =
  '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="200" viewBox="0 0 320 200" data-layout="compact">' +
  "<title>Cache race compact</title>" +
  '<g data-part-id="read" data-sources="o14"><rect x="8" y="8" width="60" height="20"/></g>' +
  "</svg>";

function clone(value) {
  return JSON.parse(JSON.stringify(value));
}

function plan(overrides = {}) {
  return Object.assign(clone(BASE_PLAN), overrides);
}

function update({
  request_id = "r1",
  scene_id = "s1",
  rev = 1,
  final = false,
  plan: p = null,
  variants = [],
} = {}) {
  return {
    v: 1,
    request_id,
    scene_id,
    rev,
    final,
    plan: p || { ...clone(BASE_PLAN), parts: [] },
    variants,
  };
}

function variant(layout = "wide", svg = SVG_WIDE, width = 640, height = 240) {
  return { layout, width, height, svg };
}

const OPTS = { sourceIds: SOURCE_IDS };

function apply(state, ev, opts = OPTS) {
  return runtime.applySceneUpdate(state, ev, opts);
}

/* ====================================================================== */
/* SVG sanitizer                                                          */
/* ====================================================================== */

test("sanitizeSvg accepts supported SVG and preserves data-part-id/data-sources", () => {
  const res = runtime.sanitizeSvg(SVG_WIDE);
  assert.equal(res.ok, true, JSON.stringify(res.errors));
  assert.equal(res.svg, SVG_WIDE);
  assert.match(res.svg, /data-part-id="read"/);
  assert.match(res.svg, /data-sources="o14"/);
  assert.match(res.svg, /url\(#s1-arrow\)/);
});

test("sanitizeSvg rejects script, foreignObject, handlers and external URLs", () => {
  const cases = [
    ['<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "BLOCKED_TAG"],
    ['<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div>x</div></foreignObject></svg>', "BLOCKED_TAG"],
    ['<svg xmlns="http://www.w3.org/2000/svg"><g onclick="alert(1)"><rect/></g></svg>', "EVENT_HANDLER"],
    ['<svg xmlns="http://www.w3.org/2000/svg"><g onmouseover=\'alert(1)\'><rect/></g></svg>', "EVENT_HANDLER"],
    ['<svg xmlns="http://www.w3.org/2000/svg"><image href="https://evil.example/x.png"/></svg>', "EXTERNAL_URL"],
    ['<svg xmlns="http://www.w3.org/2000/svg"><a xlink:href="javascript:alert(1)"><text>x</text></a></svg>', "EXTERNAL_URL"],
    ['<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://evil.example/p)"/></svg>', "EXTERNAL_URL"],
    // <style> elements are rejected outright (regression #20).
    ['<svg xmlns="http://www.w3.org/2000/svg"><style>@import url(https://evil.example/x.css);</style></svg>', "BLOCKED_TAG"],
    ['<!DOCTYPE svg [<!ENTITY x "y">]><svg xmlns="http://www.w3.org/2000/svg"></svg>', "FORBIDDEN_MARKUP"],
    ['<div><svg></svg></div>', "NOT_SVG"],
    ["<svg></svg><script>x</script>", "BLOCKED_TAG"],
    ["not markup", "NOT_SVG"],
  ];
  for (const [svg, code] of cases) {
    const res = runtime.sanitizeSvg(svg);
    assert.equal(res.ok, false, "expected reject for: " + svg);
    assert.equal(res.svg, null);
    assert.ok(
      res.errors.some((e) => e.code === code),
      `expected ${code} for ${svg}, got ${JSON.stringify(res.errors)}`
    );
  }
  assert.equal(runtime.sanitizeSvg(null).ok, false);
  assert.equal(runtime.sanitizeSvg("").ok, false);
});

test("regression #20: sanitizer validates root and descendants against allowlists", () => {
  // <style> elements are rejected outright, even with benign content.
  assert.equal(runtime.sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg"><style>rect{fill:red}</style></svg>').ok, false);
  assert.ok(
    runtime
      .sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg"><style>rect{fill:red}</style></svg>')
      .errors.some((e) => e.code === "BLOCKED_TAG")
  );
  // Non-local href / xlink:href references are rejected.
  for (const svg of [
    '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><a xlink:href="https://evil.example/x"><text>x</text></a></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><use href="https://evil.example/f"/></svg>',
    '<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(https://evil.example/p)"/></svg>',
  ]) {
    const res = runtime.sanitizeSvg(svg);
    assert.equal(res.ok, false, "expected reject for: " + svg);
    assert.ok(res.errors.some((e) => e.code === "EXTERNAL_URL"), JSON.stringify(res.errors));
  }
  // Local fragment references survive.
  assert.equal(
    runtime.sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="#glyph"/><a href="#sec"><text>x</text></a></svg>').ok,
    true
  );
  // Disallowed attributes on the root element are rejected.
  for (const [svg, code] of [
    ['<svg xmlns="http://www.w3.org/2000/svg" tabindex="1"></svg>', "DISALLOWED_ATTR"],
    ['<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"></svg>', "EVENT_HANDLER"],
    ['<svg xmlns="http://www.w3.org/2000/svg" bogus="1"></svg>', "DISALLOWED_ATTR"],
  ]) {
    const res = runtime.sanitizeSvg(svg);
    assert.equal(res.ok, false, "expected reject for: " + svg);
    assert.ok(res.errors.some((e) => e.code === code), JSON.stringify(res.errors));
  }
  // Disallowed descendant tags/attributes are rejected.
  assert.equal(runtime.sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg"><foreignObject><div>x</div></foreignObject></svg>').ok, false);
  assert.ok(
    runtime.sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg"><image src="https://evil.example/x.png"/></svg>').errors.some((e) => e.code === "DISALLOWED_TAG")
  );
  assert.ok(
    runtime.sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg"><rect bogus="1"/></svg>').errors.some((e) => e.code === "DISALLOWED_ATTR")
  );
  // Root must be a single complete <svg> element.
  assert.equal(runtime.sanitizeSvg('<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg><rect/>').ok, false);
  assert.equal(runtime.sanitizeSvg('leading text <svg xmlns="http://www.w3.org/2000/svg"></svg>').ok, false);
  // Supported markup (root attrs, defs, marker, data-*) still passes.
  assert.equal(runtime.sanitizeSvg(SVG_WIDE).ok, true);
});

/* ====================================================================== */
/* Streaming / state machine                                              */
/* ====================================================================== */

test("accepts initial prefix then final; ignores duplicate, stale, and post-final updates", () => {
  let state = runtime.createRuntimeState();
  let res = apply(state, clone(initialFixture.input));
  assert.equal(res.accepted, true);
  assert.equal(res.status, "streaming");
  assert.equal(res.firstOwned, true);
  state = res.state;
  assert.equal(state.activeRequestId, "r1");
  assert.equal(state.activeSceneId, "s1");
  assert.equal(state.scenes.s1.answer, BASE_PLAN.answer);
  assert.equal(runtime.isSuppressed(state, "r1"), true);
  assert.equal(runtime.isSuppressed(state, "s1"), true);

  // duplicate revision
  res = apply(state, clone(initialFixture.input));
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "duplicate_revision");
  assert.equal(res.state, state);

  // rev 2 partial with parts but no variants yet
  const rev2 = update({
    rev: 2,
    final: false,
    plan: plan(),
    variants: [],
  });
  res = apply(state, rev2);
  assert.equal(res.accepted, true);
  assert.equal(res.status, "streaming");
  state = res.state;
  assert.equal(state.scenes.s1.parts.length, 7);
  assert.equal(state.scenes.s1.partsById.write.op, "event");
  assert.equal(state.scenes.s1.variants.length, 0);

  // stale revision (rev 1 after rev 2)
  res = apply(state, clone(initialFixture.input));
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "stale_revision");

  // final rev 3
  res = apply(state, clone(finalFixture.input));
  assert.equal(res.accepted, true);
  assert.equal(res.status, "final");
  assert.equal(res.final, true);
  state = res.state;
  assert.equal(state.scenes.s1.final, true);
  assert.equal(state.scenes.s1.variants.length, 1);
  assert.equal(state.scenes.s1.variants[0].layout, "wide");
  assert.equal(state.requests.r1.finalized, true);

  // events after finalization are ignored, even with a higher rev
  res = apply(
    state,
    update({ rev: 4, final: true, plan: plan(), variants: [variant()] })
  );
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "after_final");
  assert.equal(res.state, state);
});

test("superseded requests are ignored and their scenes removed", () => {
  let state = runtime.createRuntimeState();
  state = apply(state, clone(initialFixture.input)).state;
  assert.equal(Object.keys(state.scenes).length, 1);

  // new request r2 supersedes r1
  const r2 = update({ request_id: "r2", scene_id: "s2", rev: 1, final: false, plan: plan() });
  let res = apply(state, r2);
  assert.equal(res.accepted, true);
  assert.equal(res.firstOwned, true);
  state = res.state;
  assert.equal(state.activeRequestId, "r2");
  assert.equal(state.requests.r1.superseded, true);
  assert.equal(state.scenes.s1, undefined);
  assert.equal(Object.keys(state.scenes).length, 1);
  assert.equal(state.scenes.s2.request_id, "r2");

  // late r1 event is ignored
  const late = update({ request_id: "r1", scene_id: "s1", rev: 2, final: true, plan: plan(), variants: [variant()] });
  res = apply(state, late);
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "superseded_request");
  assert.equal(res.state, state);

  // late r1 final does not resurrect a scene
  assert.equal(Object.keys(state.scenes).length, 1);
  assert.equal(state.scenes.s1, undefined);
});

test("invalid partial update is discarded without changing state", () => {
  let state = runtime.createRuntimeState();
  state = apply(state, clone(initialFixture.input)).state;
  const before = state;
  const bad = update({ rev: 2, final: false, plan: plan() });
  bad.plan.parts[2].refs = ["a", "b"]; // event arity violation
  const res = apply(state, bad);
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "invalid_update");
  assert.equal(res.state, before);
  assert.ok(res.errors.length > 0);

  // unknown source reference also rejected
  const bad2 = update({ rev: 2, final: false, plan: plan() });
  bad2.plan.parts[0].sources = ["nope"];
  const res2 = apply(state, bad2);
  assert.equal(res2.accepted, false);
  assert.equal(res2.state, before);
});

test("invalid final retains only the validated sentence or returns a recovery prompt", () => {
  // Case 1: previous sentence exists
  let state = runtime.createRuntimeState();
  state = apply(state, clone(initialFixture.input)).state;
  const brokenFinal = update({
    rev: 2,
    final: true,
    plan: plan(),
    variants: [variant()],
  });
  brokenFinal.plan.parts[0].op = "bogus";
  let res = apply(state, brokenFinal);
  assert.equal(res.accepted, true);
  assert.equal(res.recovered, true);
  assert.equal(res.status, "sentence_only");
  state = res.state;
  assert.equal(state.scenes.s1.status, "sentence_only");
  assert.equal(state.scenes.s1.final, true);
  assert.equal(state.scenes.s1.answer, BASE_PLAN.answer);
  assert.equal(state.scenes.s1.parts.length, 0);
  assert.equal(state.scenes.s1.variants.length, 0);
  assert.equal(state.scenes.s1.error.code, "INVALID_FINAL");
  assert.equal(state.requests.r1.finalized, true);
  assert.equal(runtime.computeOutcome(state).total, 0);

  // events after recovered final ignored
  const after = apply(state, update({ rev: 3, final: true, plan: plan(), variants: [variant()] }));
  assert.equal(after.accepted, false);
  assert.equal(after.reason, "after_final");

  // Case 2: no prior sentence and no valid sentence in the final
  let state2 = runtime.createRuntimeState();
  const badFinal = update({
    rev: 1,
    final: true,
    plan: { ...plan(), parts: [] },
    variants: [],
  });
  badFinal.plan.mode = "nope";
  const res2 = apply(state2, badFinal);
  assert.equal(res2.accepted, true);
  assert.equal(res2.recovered, true);
  assert.equal(res2.status, "recovery");
  state2 = res2.state;
  assert.equal(state2.scenes.s1.status, "recovery");
  assert.equal(state2.scenes.s1.answer, runtime.RECOVERY_PROMPT);
  assert.equal(state2.scenes.s1.parts.length, 0);
  assert.equal(state2.scenes.s1.variants.length, 0);
});

test("final with unsafe SVG falls back to the validated sentence only", () => {
  let state = runtime.createRuntimeState();
  state = apply(state, clone(initialFixture.input)).state;
  const badSvg = update({
    rev: 2,
    final: true,
    plan: plan(),
    variants: [variant("wide", '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')],
  });
  const res = apply(state, badSvg);
  assert.equal(res.accepted, true);
  assert.equal(res.recovered, true);
  assert.equal(res.status, "sentence_only");
  state = res.state;
  assert.equal(state.scenes.s1.answer, BASE_PLAN.answer);
  assert.equal(state.scenes.s1.variants.length, 0);
  assert.equal(state.scenes.s1.parts.length, 0);
});

test("final scene without any variant keeps the sentence only", () => {
  let state = runtime.createRuntimeState();
  const res = apply(
    state,
    update({ rev: 1, final: true, plan: plan(), variants: [] })
  );
  assert.equal(res.accepted, true);
  assert.equal(res.status, "sentence_only");
  assert.equal(res.state.scenes.s1.parts.length, 0);
  assert.equal(res.state.scenes.s1.answer, BASE_PLAN.answer);
});

/* ====================================================================== */
/* Effects, stepping, swap, rewind, row selection                         */
/* ====================================================================== */

test("runEffects implements observe/clear/put_observed/put_new and rejects missing copies", () => {
  const parts = {
    read: { id: "read", effect: "observe", label: "Fetch begins" },
    drop: { id: "drop", effect: "clear", label: "Delete entry" },
    write: { id: "write", effect: "put_observed", label: "Store old result" },
    fresh: { id: "fresh", effect: "put_new", label: "Store new result" },
  };
  let r = runtime.runEffects([], parts);
  assert.equal(r.value, "old");
  assert.equal(r.hasCopy, false);

  r = runtime.runEffects(["read"], parts);
  assert.equal(r.value, "old");
  assert.equal(r.copy, "old");
  assert.equal(r.hasCopy, true);

  r = runtime.runEffects(["read", "drop"], parts);
  assert.equal(r.value, null);
  assert.equal(r.copy, "old");

  r = runtime.runEffects(["read", "drop", "write"], parts);
  assert.equal(r.value, "old");
  assert.equal(r.error, null);

  r = runtime.runEffects(["read", "write", "drop"], parts);
  assert.equal(r.value, null);
  assert.equal(r.hasCopy, true);

  r = runtime.runEffects(["read", "drop", "fresh"], parts);
  assert.equal(r.value, "new");

  // put_observed before observe: missing copy is rejected, value unchanged
  r = runtime.runEffects(["drop", "write"], parts);
  assert.equal(r.value, null);
  assert.equal(r.error.code, "MISSING_COPY");
  assert.equal(r.error.eventId, "write");
  assert.deepEqual(r.executed, ["drop"]);
});

function sceneWithFinal(extra = {}) {
  let state = runtime.createRuntimeState();
  state = apply(state, clone(initialFixture.input)).state;
  const res = apply(
    state,
    update({
      rev: 2,
      final: true,
      plan: plan(extra.plan || {}),
      variants: extra.variants || [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)],
    })
  );
  assert.equal(res.accepted, true);
  return res.state;
}

test("step forward/backward, rewind and swap recompute the outcome from initial state", () => {
  let state = sceneWithFinal();
  let o = runtime.computeOutcome(state);
  assert.equal(o.step, 0);
  assert.equal(o.total, 3);
  assert.equal(o.value, "old");
  assert.equal(o.hasCopy, false);
  assert.equal(o.currentEventId, null);
  assert.deepEqual(state.scenes.s1.eventOrder, ["read", "drop", "write"]);

  state = runtime.reduceEvent(state, { type: "step_forward" });
  o = runtime.computeOutcome(state);
  assert.equal(o.step, 1);
  assert.equal(o.currentEventId, "read");
  assert.equal(o.value, "old");
  assert.equal(o.hasCopy, true);
  assert.equal(o.copy, "old");

  state = runtime.reduceEvent(state, { type: "step_forward" });
  o = runtime.computeOutcome(state);
  assert.equal(o.step, 2);
  assert.equal(o.currentEventId, "drop");
  assert.equal(o.value, null);
  assert.equal(o.copy, "old");

  state = runtime.reduceEvent(state, { type: "step_forward" });
  o = runtime.computeOutcome(state);
  assert.equal(o.step, 3);
  assert.equal(o.currentEventId, "write");
  assert.equal(o.value, "old");
  assert.match(o.summary, /Cache holds the old value/);

  // forward at end is a no-op
  const atEnd = runtime.reduceEvent(state, { type: "step_forward" });
  assert.equal(atEnd, state);

  // backward
  state = runtime.reduceEvent(state, { type: "step_backward" });
  o = runtime.computeOutcome(state);
  assert.equal(o.step, 2);
  assert.equal(o.value, null);

  // rewind
  state = runtime.reduceEvent(state, { type: "rewind" });
  o = runtime.computeOutcome(state);
  assert.equal(o.step, 0);
  assert.equal(o.value, "old");
  assert.equal(o.hasCopy, false);
  assert.equal(o.currentEventId, null);

  // seek clamps
  state = runtime.seek(state, 99);
  assert.equal(runtime.computeOutcome(state).step, 3);
  state = runtime.seek(state, -5);
  assert.equal(runtime.computeOutcome(state).step, 0);
  state = runtime.seek(state, 2);

  // swap: move deletion after the write -> empty cache at step 3
  state = runtime.reduceEvent(state, { type: "swap", partId: "order" });
  assert.deepEqual(state.scenes.s1.eventOrder, ["read", "write", "drop"]);
  assert.equal(state.scenes.s1.swaps.order, true);
  state = runtime.seek(state, 3);
  o = runtime.computeOutcome(state);
  assert.equal(o.value, null);
  assert.equal(o.hasCopy, true);
  assert.match(o.summary, /Cache is empty/);

  // swap back restores stale value
  state = runtime.reduceEvent(state, { type: "swap", partId: "order" });
  assert.deepEqual(state.scenes.s1.eventOrder, ["read", "drop", "write"]);
  assert.equal(state.scenes.s1.swaps.order, undefined);
  o = runtime.computeOutcome(state);
  assert.equal(o.value, "old");

  // invalid swap target is a no-op
  assert.equal(runtime.reduceEvent(state, { type: "swap", partId: "read" }), state);
  assert.equal(runtime.reduceEvent(state, { type: "swap", partId: "missing" }), state);
});

test("out-of-order search result: put_new and missing-copy swap outcome", () => {
  const searchParts = [
    { id: "q", op: "event", effect: "observe", label: "Query sent", refs: ["l1"], sources: [] },
    { id: "old", op: "event", effect: "put_observed", label: "Older result arrives", refs: ["l1"], sources: [] },
    { id: "new", op: "event", effect: "put_new", label: "Newer result arrives", refs: ["l1"], sources: [] },
    { id: "l1", op: "lane", effect: "none", label: "Network", refs: [], sources: [] },
    { id: "st", op: "stepper", effect: "none", label: "Step", refs: ["q", "old", "new"], sources: [] },
    { id: "sw", op: "swap", effect: "none", label: "Newer first", refs: ["q", "new"], sources: [] },
  ];
  // Contract requires forward refs to be absent; reorder so lanes precede events.
  const ordered = [searchParts[3], searchParts[0], searchParts[1], searchParts[2], searchParts[4], searchParts[5]];
  let state = runtime.createRuntimeState();
  const res = apply(
    state,
    update({
      rev: 1,
      final: true,
      plan: plan({ parts: ordered }),
      variants: [variant("wide", SVG_WIDE)],
    })
  );
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []));
  state = runtime.seek(res.state, 3);
  let o = runtime.computeOutcome(state);
  assert.equal(o.value, "new");
  // swap q and new -> [new, old, q]: put_observed reads a missing copy
  state = runtime.reduceEvent(state, { type: "swap", partId: "sw" });
  assert.deepEqual(state.scenes.s1.eventOrder, ["new", "old", "q"]);
  state = runtime.seek(state, 3);
  o = runtime.computeOutcome(state);
  assert.equal(o.error.code, "MISSING_COPY");
  assert.equal(o.error.eventId, "old");
  // the rejected put_observed leaves the previous value untouched
  assert.equal(o.value, "new");
  assert.equal(o.hasCopy, false);
  assert.equal(o.events[1].status, "error");
  assert.equal(o.events[2].status, "pending");
});

test("select_row masks later columns for a matrix", () => {
  const matrixPlan = {
    v: 1,
    mode: "scene",
    answer: "Token 3 cannot see token 4.",
    anchor: "o14",
    basis: "illustration",
    parts: [
      { id: "n1", op: "node", effect: "none", label: "Token 1", refs: [], sources: ["o14"] },
      { id: "n2", op: "node", effect: "none", label: "Token 2", refs: [], sources: ["o14"] },
      { id: "n3", op: "node", effect: "none", label: "Token 3", refs: [], sources: ["o14"] },
      { id: "n4", op: "node", effect: "none", label: "Token 4", refs: [], sources: ["o15"] },
      { id: "m", op: "matrix", effect: "none", label: "Causal mask", refs: ["n1", "n2", "n3", "n4"], sources: ["o14"] },
    ],
  };
  let state = runtime.createRuntimeState();
  const res = apply(
    state,
    update({ rev: 1, final: true, plan: matrixPlan, variants: [variant("wide", SVG_WIDE)] })
  );
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []));
  state = res.state;
  assert.equal(runtime.computeOutcome(state).mask, null);

  state = runtime.reduceEvent(state, { type: "select_row", rowId: "n3" });
  let o = runtime.computeOutcome(state);
  assert.equal(o.mask.partId, "m");
  assert.equal(o.mask.selectedRow, "n3");
  assert.equal(o.mask.rowIndex, 2);
  assert.deepEqual(o.mask.unavailable, ["n4"]);
  assert.match(o.summary, /Row 3 selected/);
  assert.match(o.summary, /Unavailable columns: Token 4/);

  // row not in refs is rejected
  const unchanged = runtime.reduceEvent(state, { type: "select_row", rowId: "nope" });
  assert.equal(unchanged, state);

  // change row -> fewer unavailable columns
  state = runtime.reduceEvent(state, { type: "select_row", rowId: "n4" });
  o = runtime.computeOutcome(state);
  assert.deepEqual(o.mask.unavailable, []);
  state = runtime.reduceEvent(state, { type: "select_row", rowId: "n1" });
  o = runtime.computeOutcome(state);
  assert.deepEqual(o.mask.unavailable, ["n2", "n3", "n4"]);
});

test("later revisions preserve selected step, swaps, row, drag, focus and variant", () => {
  let state = runtime.createRuntimeState();
  state = apply(state, clone(initialFixture.input)).state;
  // rev 2: partial parts, one variant
  state = apply(
    state,
    update({
      rev: 2,
      final: false,
      plan: plan(),
      variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)],
    })
  ).state;
  state = runtime.reduceEvent(state, { type: "step_forward" });
  state = runtime.reduceEvent(state, { type: "swap", partId: "order" });
  state = runtime.reduceEvent(state, { type: "drag", x: 321, y: 123 });
  state = runtime.reduceEvent(state, { type: "focus", key: "play:step_forward" });
  state = runtime.reduceEvent(state, { type: "select_variant", layout: "compact" });

  // rev 3: final with the same stable part IDs
  const res = apply(
    state,
    update({
      rev: 3,
      final: true,
      plan: plan(),
      variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)],
    })
  );
  assert.equal(res.accepted, true);
  state = res.state;
  const scene = state.scenes.s1;
  assert.equal(scene.selectedStep, 1);
  assert.deepEqual(scene.swaps, { order: true });
  assert.deepEqual(scene.eventOrder, ["read", "write", "drop"]);
  assert.deepEqual(scene.drag, { x: 321, y: 123 });
  assert.equal(scene.focusKey, "play:step_forward");
  assert.equal(scene.selectedVariant, "compact");
  assert.equal(runtime.computeOutcome(state).currentEventId, "read");
  assert.equal(runtime.computeOutcome(state).value, "old");

  // step is clamped when the sequence shrinks
  const smallPlan = plan({
    parts: [
      { id: "a", op: "lane", effect: "none", label: "Reader", refs: [], sources: ["o14"] },
      { id: "read", op: "event", effect: "observe", label: "Fetch begins", refs: ["a"], sources: ["o14"] },
      { id: "play", op: "stepper", effect: "none", label: "Step through", refs: ["read"], sources: [] },
    ],
  });
  let state2 = runtime.createRuntimeState();
  state2 = apply(
    state2,
    update({ rev: 1, final: false, plan: smallPlan, variants: [] })
  ).state;
  state2 = runtime.seek(state2, 1);
  const res2 = apply(
    state2,
    update({
      rev: 2,
      final: true,
      plan: smallPlan,
      variants: [variant("wide", SVG_WIDE)],
    })
  );
  assert.equal(res2.accepted, true);
  assert.equal(res2.state.scenes.s1.selectedStep, 1);
});

test("quiet mode renders no content and mark mode keeps its anchor", () => {
  let state = runtime.createRuntimeState();
  const quiet = apply(
    state,
    update({
      rev: 1,
      final: true,
      plan: { v: 1, mode: "quiet", answer: "", anchor: "", basis: "source", parts: [] },
      variants: [],
    })
  );
  assert.equal(quiet.accepted, true);
  assert.equal(quiet.status, "quiet");
  assert.equal(quiet.state.scenes.s1.answer, "");

  const mark = apply(
    runtime.createRuntimeState(),
    update({
      rev: 1,
      final: true,
      plan: { v: 1, mode: "mark", answer: "Deletion happens here.", anchor: "o20", basis: "source", parts: [] },
      variants: [],
    })
  );
  assert.equal(mark.accepted, true);
  assert.equal(mark.status, "final");
  assert.equal(mark.state.scenes.s1.anchor, "o20");
});

/* ====================================================================== */
/* Minimal DOM stub (no jsdom)                                            */
/* ====================================================================== */

class StubClassList {
  constructor(el) {
    this.el = el;
  }
  _set() {
    return new Set(String(this.el.getAttribute("class") || "").split(/\s+/).filter(Boolean));
  }
  _write(set) {
    this.el.setAttribute("class", Array.from(set).join(" "));
  }
  add(...names) {
    const s = this._set();
    names.forEach((n) => s.add(n));
    this._write(s);
  }
  remove(...names) {
    const s = this._set();
    names.forEach((n) => s.delete(n));
    this._write(s);
  }
  contains(name) {
    return this._set().has(name);
  }
}

class StubText {
  constructor(doc, text) {
    this.ownerDocument = doc;
    this.nodeType = 3;
    this.parentNode = null;
    this._text = String(text);
  }
  get textContent() {
    return this._text;
  }
  set textContent(v) {
    this._text = String(v);
  }
}

function makeEvent(type, props = {}) {
  const ev = Object.assign(
    {
      type,
      target: null,
      currentTarget: null,
      defaultPrevented: false,
      _stopped: false,
      preventDefault() {
        this.defaultPrevented = true;
      },
      stopPropagation() {
        this._stopped = true;
      },
    },
    props
  );
  return ev;
}

class StubElement {
  constructor(doc, tag, ns) {
    this.ownerDocument = doc;
    this.tagName = String(tag);
    this.localName = String(tag).toLowerCase().replace(/^.*:/, "");
    this.namespaceURI = ns || null;
    this.nodeType = 1;
    this.attributes = [];
    this.children = [];
    this.parentNode = null;
    this.style = {};
    this._listeners = {};
    this._text = "";
    this._rect = null;
    this.classList = new StubClassList(this);
  }
  get childNodes() {
    return this.children;
  }
  setAttribute(name, value) {
    const s = String(value);
    const existing = this.attributes.find((a) => a.name === name);
    if (existing) existing.value = s;
    else this.attributes.push({ name, value: s });
  }
  getAttribute(name) {
    const a = this.attributes.find((x) => x.name === name);
    return a ? a.value : null;
  }
  removeAttribute(name) {
    const i = this.attributes.findIndex((a) => a.name === name);
    if (i >= 0) this.attributes.splice(i, 1);
  }
  hasAttribute(name) {
    return this.attributes.some((a) => a.name === name);
  }
  appendChild(child) {
    if (child.parentNode) child.parentNode.removeChild(child);
    child.parentNode = this;
    this.children.push(child);
    return child;
  }
  removeChild(child) {
    const i = this.children.indexOf(child);
    if (i >= 0) this.children.splice(i, 1);
    child.parentNode = null;
    return child;
  }
  remove() {
    if (this.parentNode) this.parentNode.removeChild(this);
  }
  get textContent() {
    if (!this.children.length) return this._text;
    return this._text + this.children.map((c) => c.textContent).join("");
  }
  set textContent(v) {
    for (const c of this.children) c.parentNode = null;
    this.children = [];
    this._text = String(v);
  }
  addEventListener(type, fn) {
    (this._listeners[type] || (this._listeners[type] = [])).push(fn);
  }
  removeEventListener(type, fn) {
    const list = this._listeners[type];
    if (!list) return;
    const i = list.indexOf(fn);
    if (i >= 0) list.splice(i, 1);
  }
  dispatchEvent(ev) {
    if (!ev.target) ev.target = this;
    let cur = this;
    while (cur) {
      ev.currentTarget = cur;
      const list = cur._listeners && cur._listeners[ev.type];
      if (list) {
        for (const fn of list.slice()) {
          fn.call(cur, ev);
          if (ev._stopped) break;
        }
      }
      if (ev._stopped) break;
      cur = cur.parentNode;
    }
    return !ev.defaultPrevented;
  }
  click() {
    this.dispatchEvent(makeEvent("click"));
  }
  focus() {
    this.ownerDocument.activeElement = this;
  }
  blur() {
    if (this.ownerDocument.activeElement === this) this.ownerDocument.activeElement = null;
  }
  getBoundingClientRect() {
    if (this._rect) return this._rect;
    return { left: 0, top: 0, x: 0, y: 0, width: 320, height: 160, right: 320, bottom: 160 };
  }
}

class StubDocument {
  constructor() {
    this.activeElement = null;
    this._listeners = {};
    const doc = this;
    this.defaultView = {
      innerWidth: 1280,
      innerHeight: 800,
      addEventListener() {},
      removeEventListener() {},
      matchMedia() {
        return { matches: false };
      },
      getComputedStyle() {
        return {};
      },
      document: doc,
    };
  }
  createElement(tag) {
    return new StubElement(this, tag);
  }
  createElementNS(ns, tag) {
    return new StubElement(this, tag, ns);
  }
  createTextNode(text) {
    return new StubText(this, text);
  }
  addEventListener(type, fn) {
    (this._listeners[type] || (this._listeners[type] = [])).push(fn);
  }
  removeEventListener(type, fn) {
    const list = this._listeners[type];
    if (!list) return;
    const i = list.indexOf(fn);
    if (i >= 0) list.splice(i, 1);
  }
  dispatch(type, props = {}) {
    const ev = makeEvent(type, props);
    for (const fn of (this._listeners[type] || []).slice()) fn(ev);
    return ev;
  }
}

function findAll(node, pred, out = []) {
  if (!node) return out;
  if (pred(node)) out.push(node);
  for (const c of node.children || []) findAll(c, pred, out);
  return out;
}
function findOne(node, pred) {
  return findAll(node, pred)[0] || null;
}
function byClass(node, cls) {
  return findAll(node, (n) => n.classList && n.classList.contains(cls));
}
function byAction(node, action) {
  return findOne(node, (n) => n.getAttribute && n.getAttribute("data-hc-action") === action);
}
function byFocusKey(node, key) {
  return findOne(node, (n) => n.getAttribute && n.getAttribute("data-hc-focus-key") === key);
}
function makeHost() {
  const doc = new StubDocument();
  const host = doc.createElement("div");
  host._rect = { left: 0, top: 0, x: 0, y: 0, width: 1280, height: 800, right: 1280, bottom: 800 };
  return { doc, host };
}

/* ====================================================================== */
/* DOM mounting and interaction                                           */
/* ====================================================================== */

const SVG_MATRIX =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">' +
  '<g data-part-id="n1" data-sources="o14"><rect x="0" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="n2" data-sources="o14"><rect x="10" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="n3" data-sources="o14"><rect x="20" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="n4" data-sources="o15"><rect x="30" y="0" width="10" height="10"/></g>' +
  "</svg>";

function makeAdapters(overrides = {}) {
  const calls = {
    source: [],
    step: [],
    outcome: [],
    geometry: [],
    status: [],
    owned: [],
    rejected: [],
    leader: [],
  };
  const adapters = Object.assign(
    {
      getSourceIds: () => SOURCE_IDS,
      getViewport: () => ({ width: 1280, height: 800 }),
      getObstacles: () => [{ x: 0, y: 760, w: 1280, h: 40 }],
      onSourceHighlight: (sourceIds, partId, meta) => calls.source.push({ sourceIds, partId, meta }),
      onStepChange: (info) => calls.step.push(info),
      onOutcomeChange: (info) => calls.outcome.push(info),
      onGeometryChanged: (info) => calls.geometry.push(info),
      onStatusChange: (info) => calls.status.push(info),
      onSceneOwned: (info) => calls.owned.push(info),
      onRejected: (info) => calls.rejected.push(info),
      onLeaderEndpoints: (info) => calls.leader.push(info),
    },
    overrides
  );
  return { adapters, calls };
}

function withNoNetwork(fn) {
  const originalFetch = globalThis.fetch;
  const originalXhr = globalThis.XMLHttpRequest;
  let calls = 0;
  globalThis.fetch = () => {
    calls += 1;
    throw new Error("network call attempted");
  };
  globalThis.XMLHttpRequest = function () {
    calls += 1;
    throw new Error("network call attempted");
  };
  try {
    return fn(() => calls);
  } finally {
    globalThis.fetch = originalFetch;
    globalThis.XMLHttpRequest = originalXhr;
  }
}

test("DOM: mounts card, sanitized SVG, accessible controls, and emits callbacks", () => {
  withNoNetwork((networkCalls) => {
    const { doc, host } = makeHost();
    const { adapters, calls } = makeAdapters();
    const canvas = runtime.createCanvas(host, adapters);
    const r1 = canvas.accept(clone(initialFixture.input));
    assert.equal(r1.accepted, true);
    assert.equal(calls.owned.length, 1);
    assert.equal(calls.owned[0].request_id, "r1");
    assert.equal(calls.status[0].status, "streaming");

    let card = byClass(host, "hc-canvas-card")[0];
    assert.ok(card, "card mounted");
    assert.equal(card.getAttribute("data-scene-id"), "s1");
    assert.equal(card.getAttribute("data-status"), "streaming");
    assert.ok(byClass(card, "hc-canvas-progress").length === 1);
    assert.equal(byClass(card, "hc-canvas-diagram").length, 0);

    // final revision with variants
    const r2 = canvas.accept(
      update({ rev: 2, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)] })
    );
    assert.equal(r2.accepted, true);
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(card.getAttribute("data-status"), "final");
    assert.equal(byClass(card, "hc-canvas-progress").length, 0);
    assert.equal(byClass(card, "hc-canvas-diagram").length, 1);

    const svg = findOne(card, (n) => n.localName === "svg");
    assert.ok(svg, "svg mounted");
    assert.equal(svg.getAttribute("aria-hidden"), "true");
    assert.equal(svg.getAttribute("focusable"), "false");
    assert.equal(svg.getAttribute("data-hc-diagram"), "1");
    // supported attributes survive sanitization/mount
    const readG = findOne(card, (n) => n.localName === "g" && n.getAttribute("data-part-id") === "read");
    assert.ok(readG);
    assert.equal(readG.getAttribute("data-sources"), "o14");
    // nothing focusable inside the SVG subtree
    const focusableInSvg = findAll(svg, (n) => n.getAttribute && n.getAttribute("tabindex") !== null);
    assert.equal(focusableInSvg.length, 0);

    // controls are native buttons outside the SVG with accessible labels
    const next = byAction(card, "step_forward");
    assert.ok(next);
    assert.equal(next.tagName.toLowerCase(), "button");
    assert.equal(next.getAttribute("aria-label"), "Next step");
    assert.equal(next.getAttribute("aria-disabled"), "false");
    assert.equal(byAction(card, "step_backward").getAttribute("aria-disabled"), "true");
    assert.equal(byAction(card, "rewind").getAttribute("aria-disabled"), "true");
    const swap = byAction(card, "swap");
    assert.ok(swap);
    assert.equal(swap.getAttribute("aria-pressed"), "false");
    assert.equal(swap.getAttribute("aria-label"), "Delete after write");
    assert.equal(findAll(svg, (n) => n.getAttribute && n.getAttribute("data-hc-action")).length, 0);

    // illustrative basis is visible as text
    assert.equal(byClass(card, "hc-canvas-basis")[0].textContent, "Illustrative example");
    // text/aria markers accompany source highlighting (not color alone)
    assert.match(byClass(card, "hc-canvas-source-note")[0].textContent, /Affected source: none/);

    assert.equal(calls.source.length, 2);
    assert.deepEqual(calls.source[1].sourceIds, []);
    assert.equal(calls.outcome.length, 2);
    assert.equal(calls.outcome[1].outcome.value, "old");
    assert.equal(networkCalls(), 0);
    canvas.dispose();
    assert.equal(byClass(host, "hc-canvas-card").length, 0);
    assert.equal(host.children.length, 0);
  });
});

test("DOM: stepping, swapping, rewinding and row selection stay local and emit callbacks", () => {
  withNoNetwork((networkCalls) => {
    const { doc, host } = makeHost();
    const local = [];
    const { adapters, calls } = makeAdapters({onLocalInteraction: event => local.push(event.type)});
    const canvas = runtime.createCanvas(host, adapters);
    canvas.accept(
      update({ rev: 1, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)] })
    );
    let card = byClass(host, "hc-canvas-card")[0];

    // step forward -> read
    assert.deepEqual(local, []);
    byAction(card, "step_forward").click();
    card = byClass(host, "hc-canvas-card")[0];
    let lastStep = calls.step[calls.step.length - 1];
    assert.equal(lastStep.step, 1);
    assert.equal(lastStep.eventId, "read");
    assert.deepEqual(lastStep.sources, ["o14"]);
    let lastSource = calls.source[calls.source.length - 1];
    assert.deepEqual(lastSource.sourceIds, ["o14"]);
    assert.equal(lastSource.partId, "read");
    assert.equal(lastSource.meta.kind, "step");
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.hasCopy, true);
    // SVG part marker + text note + aria-current
    const readG = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "read" && n.localName === "g");
    assert.equal(readG.getAttribute("data-active"), "true");
    assert.ok(readG.classList.contains("hc-canvas-part-active"));
    assert.match(byClass(card, "hc-canvas-source-note")[0].textContent, /o14/);
    assert.match(byClass(card, "hc-canvas-source-note")[0].textContent, /Fetch begins/);
    const currentItem = byClass(card, "hc-canvas-step-item").find((n) => n.getAttribute("aria-current") === "step");
    assert.ok(currentItem);
    assert.match(currentItem.textContent, /Fetch begins/);

    // step forward twice -> write -> old value restored after clear
    byAction(card, "step_forward").click();
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.value, null);
    byAction(card, "step_forward").click();
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.value, "old");
    assert.equal(byAction(card, "step_forward").getAttribute("aria-disabled"), "true");

    // keyboard ArrowLeft steps backward
    byAction(card, "step_backward").dispatchEvent(makeEvent("keydown", { key: "ArrowLeft" }));
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(calls.step[calls.step.length - 1].step, 2);

    // rewind
    byAction(card, "rewind").click();
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(calls.step[calls.step.length - 1].step, 0);
    assert.deepEqual(calls.source[calls.source.length - 1].sourceIds, []);
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.value, "old");
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.hasCopy, false);

    // step to end, then swap -> empty cache
    byAction(card, "step_forward").click();
    byAction(byClass(host, "hc-canvas-card")[0], "step_forward").click();
    byAction(byClass(host, "hc-canvas-card")[0], "step_forward").click();
    byAction(byClass(host, "hc-canvas-card")[0], "swap").click();
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(byAction(card, "swap").getAttribute("aria-pressed"), "true");
    assert.match(byAction(card, "swap").getAttribute("aria-label"), /swapped/);
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.value, null);
    assert.match(byClass(card, "hc-canvas-outcome")[0].textContent, /Cache is empty/);

    // swap back restores stale value
    byAction(card, "swap").click();
    assert.equal(local.length, 10);
    assert.deepEqual(local.slice(-2), ["swap", "swap"]);
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(calls.outcome[calls.outcome.length - 1].outcome.value, "old");
    assert.equal(networkCalls(), 0);
    canvas.dispose();
  });
});

test("DOM: matrix row selection masks later columns with text and aria markers", () => {
  withNoNetwork((networkCalls) => {
    const { host } = makeHost();
    const { adapters, calls } = makeAdapters();
    const canvas = runtime.createCanvas(host, adapters);
    const matrixPlan = {
      v: 1,
      mode: "scene",
      answer: "Token 3 cannot see token 4.",
      anchor: "o14",
      basis: "illustration",
      parts: [
        { id: "n1", op: "node", effect: "none", label: "Token 1", refs: [], sources: ["o14"] },
        { id: "n2", op: "node", effect: "none", label: "Token 2", refs: [], sources: ["o14"] },
        { id: "n3", op: "node", effect: "none", label: "Token 3", refs: [], sources: ["o14"] },
        { id: "n4", op: "node", effect: "none", label: "Token 4", refs: [], sources: ["o15"] },
        { id: "m", op: "matrix", effect: "none", label: "Causal mask", refs: ["n1", "n2", "n3", "n4"], sources: ["o14"] },
      ],
    };
    const res = canvas.accept(
      update({ rev: 1, final: true, plan: matrixPlan, variants: [variant("wide", SVG_MATRIX)] })
    );
    assert.equal(res.accepted, true, JSON.stringify(res.errors || []));
    let card = byClass(host, "hc-canvas-card")[0];
    const rows = byClass(card, "hc-canvas-row");
    assert.equal(rows.length, 4);
    assert.equal(rows[0].getAttribute("role"), "radio");
    assert.equal(rows[0].getAttribute("aria-checked"), "false");

    // select row 3
    rows[2].click();
    card = byClass(host, "hc-canvas-card")[0];
    const rowsAfter = byClass(card, "hc-canvas-row");
    assert.equal(rowsAfter[2].getAttribute("aria-checked"), "true");
    assert.match(byClass(card, "hc-canvas-mask-note")[0].textContent, /Row 3 selected \(Token 3\)/);
    assert.match(byClass(card, "hc-canvas-mask-note")[0].textContent, /Unavailable columns: Token 4/);
    const n4 = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "n4" && n.localName === "g");
    assert.equal(n4.getAttribute("data-unavailable"), "true");
    assert.ok(n4.classList.contains("hc-canvas-part-unavailable"));
    const n3 = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "n3" && n.localName === "g");
    assert.equal(n3.getAttribute("data-selected"), "true");
    const hl = calls.source[calls.source.length - 1];
    assert.equal(hl.meta.kind, "row");
    assert.deepEqual(hl.sourceIds, ["o14"]);

    // change row to 1 -> all later columns unavailable
    byClass(card, "hc-canvas-row")[0].click();
    card = byClass(host, "hc-canvas-card")[0];
    assert.match(byClass(card, "hc-canvas-mask-note")[0].textContent, /Unavailable columns: Token 2, Token 3, Token 4/);
    assert.equal(networkCalls(), 0);
    canvas.dispose();
  });
});

test("regression #14: matrix owns the row-group; mask/select annotations join it (causal mask)", () => {
  const causalPlan = {
    v: 1,
    mode: "scene",
    answer: "Token 3 cannot see tokens 4 and 5.",
    anchor: "o14",
    basis: "illustration",
    parts: [
      { id: "t1", op: "node", effect: "none", label: "Token 1", refs: [], sources: ["o14"] },
      { id: "t2", op: "node", effect: "none", label: "Token 2", refs: [], sources: ["o14"] },
      { id: "t3", op: "node", effect: "none", label: "Token 3", refs: [], sources: ["o14"] },
      { id: "t4", op: "node", effect: "none", label: "Token 4", refs: [], sources: ["o15"] },
      { id: "t5", op: "node", effect: "none", label: "Token 5", refs: [], sources: ["o15"] },
      { id: "m", op: "matrix", effect: "none", label: "Causal mask", refs: ["t1", "t2", "t3", "t4", "t5"], sources: ["o14"] },
      { id: "k", op: "mask", effect: "none", label: "Masked out", refs: ["t4", "t5"], sources: ["o14"] },
      { id: "s3", op: "select", effect: "none", label: "Row: Token 3", refs: ["t3"], sources: ["o14"] },
    ],
  };
  let state = runtime.createRuntimeState();
  const res = apply(
    state,
    update({ rev: 1, final: false, plan: causalPlan, variants: [variant("wide", SVG_WIDE)] })
  );
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []));
  state = res.state;

  // Row selection initializes from the select annotation, owned by the matrix.
  assert.equal(state.scenes.s1.selectedRow, "t3");
  assert.equal(state.scenes.s1.selectedRowPartId, "m");

  // Unavailable-token computation derives from the OWNING matrix: selecting
  // t3 must report t4/t5 masked/unavailable (not "no unavailable tokens").
  let o = runtime.computeOutcome(state);
  assert.equal(o.mask.partId, "m");
  assert.equal(o.mask.ownerOp, "matrix");
  assert.equal(o.mask.selectPartId, "s3");
  assert.deepEqual(o.mask.maskPartIds, ["k"]);
  assert.equal(o.mask.rowIndex, 2);
  assert.deepEqual(o.mask.unavailable, ["t4", "t5"]);
  assert.match(o.summary, /Row 3 selected/);
  assert.match(o.summary, /Unavailable columns: Token 4, Token 5/);

  // Radio-group behavior derives from the owning matrix too.
  state = runtime.reduceEvent(state, { type: "select_row", partId: "m", rowId: "t1" });
  o = runtime.computeOutcome(state);
  assert.deepEqual(o.mask.unavailable, ["t2", "t3", "t4", "t5"]);
  // A select action that arrived via an annotation still resolves to the matrix.
  state = runtime.reduceEvent(state, { type: "select_row", partId: "s3", rowId: "t3" });
  assert.equal(state.scenes.s1.selectedRowPartId, "m");
  o = runtime.computeOutcome(state);
  assert.deepEqual(o.mask.unavailable, ["t4", "t5"]);

  // Final revisions preserve the selection and the action-dependent
  // row highlighting.
  assert.equal(state.scenes.s1.lastAction.type, "select_row");
  const res2 = apply(
    state,
    update({ rev: 2, final: true, plan: causalPlan, variants: [variant("wide", SVG_WIDE)] })
  );
  assert.equal(res2.accepted, true);
  state = res2.state;
  assert.equal(state.scenes.s1.selectedRow, "t3");
  assert.equal(state.scenes.s1.selectedRowPartId, "m");
  assert.equal(state.scenes.s1.lastAction.type, "select_row");
  o = runtime.computeOutcome(state);
  assert.deepEqual(o.mask.unavailable, ["t4", "t5"]);
  assert.match(o.summary, /Unavailable columns: Token 4, Token 5/);
});

const SVG_CAUSAL =
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200">' +
  '<g data-part-id="t1" data-sources="o14"><rect x="0" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="t2" data-sources="o14"><rect x="10" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="t3" data-sources="o14"><rect x="20" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="t4" data-sources="o15"><rect x="30" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="t5" data-sources="o15"><rect x="40" y="0" width="10" height="10"/></g>' +
  '<g data-part-id="m" data-sources="o14"><rect x="0" y="20" width="50" height="50"/></g>' +
  '<g data-part-id="k" data-sources="o14"><rect x="0" y="80" width="50" height="10"/></g>' +
  '<g data-part-id="s3" data-sources="o14"><rect x="0" y="100" width="50" height="10"/></g>' +
  "</svg>";

test("DOM regression #14: causal-mask controls agree; selecting t3 reports t4/t5 unavailable", () => {
  withNoNetwork((networkCalls) => {
    const { host } = makeHost();
    const { adapters, calls } = makeAdapters();
    const canvas = runtime.createCanvas(host, adapters);
    const causalPlan = {
      v: 1,
      mode: "scene",
      answer: "Token 3 cannot see tokens 4 and 5.",
      anchor: "o14",
      basis: "illustration",
      parts: [
        { id: "t1", op: "node", effect: "none", label: "Token 1", refs: [], sources: ["o14"] },
        { id: "t2", op: "node", effect: "none", label: "Token 2", refs: [], sources: ["o14"] },
        { id: "t3", op: "node", effect: "none", label: "Token 3", refs: [], sources: ["o14"] },
        { id: "t4", op: "node", effect: "none", label: "Token 4", refs: [], sources: ["o15"] },
        { id: "t5", op: "node", effect: "none", label: "Token 5", refs: [], sources: ["o15"] },
        { id: "m", op: "matrix", effect: "none", label: "Causal mask", refs: ["t1", "t2", "t3", "t4", "t5"], sources: ["o14"] },
        { id: "k", op: "mask", effect: "none", label: "Masked out", refs: ["t4", "t5"], sources: ["o14"] },
        { id: "s3", op: "select", effect: "none", label: "Row: Token 3", refs: ["t3"], sources: ["o14"] },
      ],
    };
    const res = canvas.accept(
      update({ rev: 1, final: false, plan: causalPlan, variants: [variant("wide", SVG_CAUSAL)] })
    );
    assert.equal(res.accepted, true, JSON.stringify(res.errors || []));
    let card = byClass(host, "hc-canvas-card")[0];

    // ONE row group (owned by the matrix), not three independent groups.
    assert.equal(byClass(card, "hc-canvas-rows").length, 1);
    const rows = byClass(card, "hc-canvas-row");
    assert.equal(rows.length, 5);
    // Selection initialized from the select annotation.
    assert.equal(rows[2].getAttribute("aria-checked"), "true");
    assert.equal(rows[2].getAttribute("data-part-id"), "m");

    // The outcome reflects that t4/t5 are masked/unavailable.
    assert.match(byClass(card, "hc-canvas-mask-note")[0].textContent, /Row 3 selected \(Token 3\)/);
    assert.match(byClass(card, "hc-canvas-mask-note")[0].textContent, /Unavailable columns: Token 4, Token 5/);
    const t4 = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "t4" && n.localName === "g");
    assert.equal(t4.getAttribute("data-unavailable"), "true");
    const t5 = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "t5" && n.localName === "g");
    assert.ok(t5.classList.contains("hc-canvas-part-unavailable"));
    const selAnn = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "s3" && n.localName === "g");
    assert.equal(selAnn.getAttribute("data-selected"), "true");
    const firstHl = calls.source[calls.source.length - 1];
    assert.equal(firstHl.meta.kind, "row");

    // Radio behavior derives from the owning matrix: t1 -> all later masked.
    byClass(card, "hc-canvas-row")[0].click();
    card = byClass(host, "hc-canvas-card")[0];
    assert.match(
      byClass(card, "hc-canvas-mask-note")[0].textContent,
      /Unavailable columns: Token 2, Token 3, Token 4, Token 5/
    );

    // A final revision preserves the selection and row highlighting.
    const res2 = canvas.accept(
      update({ rev: 2, final: true, plan: causalPlan, variants: [variant("wide", SVG_CAUSAL)] })
    );
    assert.equal(res2.accepted, true);
    card = byClass(host, "hc-canvas-card")[0];
    assert.equal(byClass(card, "hc-canvas-row")[0].getAttribute("aria-checked"), "true");
    assert.match(
      byClass(card, "hc-canvas-mask-note")[0].textContent,
      /Unavailable columns: Token 2, Token 3, Token 4, Token 5/
    );
    const hl = calls.source[calls.source.length - 1];
    assert.equal(hl.meta.kind, "row");
    assert.equal(networkCalls(), 0);
    canvas.dispose();
  });
});

test("DOM regression #13c: pin fallback rect matches rendered/hit bounds and is expandable", () => {
  const { host } = makeHost();
  const pinRect = { x: 200, y: 300, w: 220, h: 64 };
  const { adapters } = makeAdapters({
    solveLayout(viewport, obstacles, scenes) {
      return scenes.map((sc) => ({
        scene_id: sc.scene_id,
        layout: "pin",
        pin: true,
        expandable: true,
        rect: pinRect
      }));
    },
  });
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(
    update({ rev: 1, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  let card = byClass(host, "hc-canvas-card")[0];
  assert.ok(card.classList.contains("is-pin"));
  // The compact box IS the reported rect; content clips inside it.
  assert.equal(card.style.left, "200px");
  assert.equal(card.style.top, "300px");
  assert.equal(card.style.width, "220px");
  assert.equal(card.style.height, "64px");
  assert.equal(card.getAttribute("data-placement"), "pin");

  // Simulate browser layout: the native hit rect reported to the host equals
  // the pin rect (no content overflow beyond the reported bounds).
  card._rect = { left: 200, top: 300, x: 200, y: 300, width: 220, height: 64, right: 420, bottom: 364 };
  const geometry = canvas.updateGeometry({});
  const reported = geometry.rects.find((r) => r.scene_id === "s1");
  assert.deepEqual(reported, { scene_id: "s1", x: 200, y: 300, w: 220, h: 64 });

  // Expandable: the toggle grows the card to readable size at the same origin.
  const toggle = findOne(card, (n) => n.getAttribute && n.getAttribute("data-hc-action") === "toggle_pin");
  assert.ok(toggle, "pin card must offer an expand toggle");
  assert.equal(toggle.getAttribute("aria-expanded"), "false");
  toggle.click();
  assert.equal(canvas.getState().scenes.s1.pinExpanded, true);
  card = byClass(host, "hc-canvas-card")[0];
  assert.equal(card.getAttribute("data-pin-expanded"), "true");
  assert.equal(card.style.left, "200px");
  assert.equal(card.style.top, "300px");
  assert.equal(card.style.width, "", "expanded card sizes to content, not the pin rect");
  assert.equal(card.style.height, "");
  const toggleAfter = findOne(card, (n) => n.getAttribute && n.getAttribute("data-hc-action") === "toggle_pin");
  assert.equal(toggleAfter.getAttribute("aria-expanded"), "true");

  // Collapsing restores the compact, bounds-matching rect.
  toggleAfter.click();
  card = byClass(host, "hc-canvas-card")[0];
  assert.equal(canvas.getState().scenes.s1.pinExpanded, false);
  assert.equal(card.style.width, "220px");
  assert.equal(card.style.height, "64px");
  canvas.dispose();
});

test("DOM regression #13d: drag destinations are revalidated against hard obstacles", () => {
  const { doc, host } = makeHost();
  const { adapters } = makeAdapters({
    getObstacles: () => [{ x: 600, y: 200, w: 200, h: 200, kind: "selection" }],
  });
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(
    update({ rev: 1, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  const card = byClass(host, "hc-canvas-card")[0];
  card._rect = { left: 100, top: 100, x: 100, y: 100, width: 320, height: 160, right: 420, bottom: 260 };
  const head = byClass(card, "hc-canvas-head")[0];
  head.dispatchEvent(makeEvent("pointerdown", { clientX: 100, clientY: 100, button: 0 }));

  // Clear destination is accepted.
  doc.dispatch("pointermove", { clientX: 150, clientY: 130 });
  assert.equal(card.style.left, "150px");
  assert.equal(card.style.top, "130px");

  // Destination landing on the protected selection is rejected; the card
  // stays at its last valid position.
  doc.dispatch("pointermove", { clientX: 550, clientY: 250 });
  assert.equal(card.style.left, "150px", "drag must be clamped off the selection");
  assert.equal(card.style.top, "130px", "drag must be clamped off the selection");
  assert.deepEqual(canvas.getState().scenes.s1.drag, { x: 150, y: 130 });

  // Moving clear of the obstacle again is accepted.
  doc.dispatch("pointermove", { clientX: 60, clientY: 60 });
  assert.equal(card.style.left, "60px");
  assert.equal(card.style.top, "60px");
  doc.dispatch("pointerup", {});
  canvas.dispose();
});

test("DOM: focus is preserved across revisions and never stays inside the SVG", () => {
  const { doc, host } = makeHost();
  const { adapters } = makeAdapters();
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(
    update({ rev: 1, final: false, plan: plan(), variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)] })
  );
  let card = byClass(host, "hc-canvas-card")[0];
  let next = byAction(card, "step_forward");
  next.focus();
  assert.equal(doc.activeElement, next);

  // click-like activation keeps focus on the same control key after re-render
  next.click();
  card = byClass(host, "hc-canvas-card")[0];
  const nextAfter = byAction(card, "step_forward");
  assert.notEqual(nextAfter, next, "card re-rendered");
  assert.equal(doc.activeElement, nextAfter);
  assert.equal(canvas.getState().scenes.s1.focusKey, "play:step_forward");

  // later streaming revision keeps focus and selected step
  canvas.accept(
    update({ rev: 2, final: false, plan: plan(), variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)] })
  );
  card = byClass(host, "hc-canvas-card")[0];
  assert.equal(doc.activeElement, byAction(card, "step_forward"));
  assert.equal(canvas.getState().scenes.s1.selectedStep, 1);

  // focus moved into the SVG subtree is pushed back out on the next render
  const svgChild = findOne(card, (n) => n.getAttribute && n.getAttribute("data-part-id") === "read");
  assert.ok(svgChild);
  doc.activeElement = svgChild;
  canvas.accept(
    update({ rev: 3, final: false, plan: plan(), variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)] })
  );
  card = byClass(host, "hc-canvas-card")[0];
  assert.equal(doc.activeElement, card);
  assert.equal(card.getAttribute("data-hc-focus-key"), "card");

  // focus outside the canvas is not stolen
  const outside = doc.createElement("input");
  doc.activeElement = outside;
  canvas.accept(
    update({ rev: 4, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE), variant("compact", SVG_COMPACT, 320, 200)] })
  );
  assert.equal(doc.activeElement, outside);
  assert.equal(canvas.getState().scenes.s1.selectedStep, 1);
  canvas.dispose();
});

test("DOM: placement delegates to solveLayout, refreshes geometry, and preserves drag", () => {
  const { doc, host } = makeHost();
  const solverCalls = [];
  const { adapters, calls } = makeAdapters({
    solveLayout(viewport, obstacles, scenes) {
      solverCalls.push({ viewport, obstacles, scenes });
      return scenes.map((sc) => ({
        scene_id: sc.scene_id,
        layout: "wide",
        rect: { x: 100, y: 120, w: 360, h: 200 },
      }));
    },
    getAnchorRect(anchor) {
      return anchor === "o15" ? { x: 0.22, y: 0.41, w: 0.44, h: 0.025 } : null;
    },
  });
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(
    update({ rev: 1, final: false, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  let card = byClass(host, "hc-canvas-card")[0];
  assert.equal(solverCalls.length, 1);
  assert.equal(solverCalls[0].viewport.width, 1280);
  assert.equal(solverCalls[0].obstacles.length, 1);
  assert.equal(solverCalls[0].scenes[0].scene_id, "s1");
  assert.ok(solverCalls[0].scenes[0].width > 0);
  assert.equal(card.style.left, "100px");
  assert.equal(card.style.top, "120px");
  assert.equal(card.style.width, "360px");
  assert.equal(card.getAttribute("data-placement"), "solved");
  assert.equal(card.getAttribute("data-layout"), "wide");
  assert.ok(calls.geometry.length >= 1);
  assert.equal(calls.geometry[calls.geometry.length - 1].rects.length, 1);
  assert.equal(calls.geometry[calls.geometry.length - 1].leaders.length, 1);
  assert.equal(calls.geometry[calls.geometry.length - 1].leaders[0].anchor, "o15");
  assert.equal(calls.leader.length, 1);

  // drag via pointer events updates style and survives the next revision
  card._rect = { left: 100, top: 120, x: 100, y: 120, width: 360, height: 200, right: 460, bottom: 320 };
  const head = byClass(card, "hc-canvas-head")[0];
  head.dispatchEvent(makeEvent("pointerdown", { clientX: 50, clientY: 50, button: 0 }));
  doc.dispatch("pointermove", { clientX: 90, clientY: 80 });
  assert.equal(card.style.left, "140px");
  assert.equal(card.style.top, "150px");
  assert.equal(card.getAttribute("data-placement"), "drag");
  doc.dispatch("pointerup", {});
  assert.deepEqual(canvas.getState().scenes.s1.drag, { x: 140, y: 150 });
  const geomAfterDrag = calls.geometry[calls.geometry.length - 1];
  assert.equal(geomAfterDrag.scenes[0].pinned, true);
  assert.equal(geomAfterDrag.scenes[0].x, 140);

  canvas.accept(
    update({ rev: 2, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  card = byClass(host, "hc-canvas-card")[0];
  assert.equal(card.style.left, "140px");
  assert.equal(card.style.top, "150px");
  assert.equal(card.getAttribute("data-placement"), "drag");

  // updateGeometry re-invokes the solver with the new viewport
  const before = solverCalls.length;
  const geometry = canvas.updateGeometry({ viewport: { width: 1000, height: 700 }, obstacles: [] });
  assert.equal(solverCalls.length, before + 1);
  assert.equal(solverCalls[solverCalls.length - 1].viewport.width, 1000);
  assert.equal(geometry.viewport.width, 1000);
  assert.equal(geometry.scenes[0].pinned, true);
  canvas.dispose();
});

test("DOM: falls back to a host-provided rect when no solveLayout adapter exists", () => {
  const { host } = makeHost();
  const { adapters } = makeAdapters({ fallbackRect: { x: 20, y: 30, width: 300, height: 180 } });
  delete adapters.solveLayout;
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(
    update({ rev: 1, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  const card = byClass(host, "hc-canvas-card")[0];
  assert.equal(card.style.left, "20px");
  assert.equal(card.style.top, "30px");
  assert.equal(card.style.width, "300px");
  assert.equal(card.getAttribute("data-placement"), "solved");
  canvas.dispose();
});

test("DOM: invalid final shows sentence only (no controls, no stale diagram); recovery shows prompt", () => {
  const { host } = makeHost();
  const { adapters, calls } = makeAdapters();
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(clone(initialFixture.input));
  let card = byClass(host, "hc-canvas-card")[0];
  assert.equal(byClass(card, "hc-canvas-progress").length, 1);

  const broken = update({ rev: 2, final: true, plan: plan(), variants: [variant()] });
  broken.plan.parts[0].op = "bogus";
  const res = canvas.accept(broken);
  assert.equal(res.accepted, true);
  assert.equal(res.recovered, true);
  card = byClass(host, "hc-canvas-card")[0];
  assert.equal(card.getAttribute("data-status"), "sentence_only");
  assert.equal(byClass(card, "hc-canvas-progress").length, 0);
  assert.equal(byClass(card, "hc-canvas-diagram").length, 0);
  assert.equal(byClass(card, "hc-canvas-controls").length, 0);
  assert.equal(findAll(card, (n) => n.localName === "button").length, 0);
  assert.equal(byClass(card, "hc-canvas-answer")[0].textContent, BASE_PLAN.answer);
  assert.equal(calls.status[calls.status.length - 1].status, "sentence_only");

  // A second canvas with no prior sentence gets a recovery prompt
  const host2 = makeHost();
  const canvas2 = runtime.createCanvas(host2.host, makeAdapters().adapters);
  const bad = update({ rev: 1, final: true, plan: { ...plan(), parts: [] }, variants: [] });
  bad.plan.mode = "bogus";
  const res2 = canvas2.accept(bad);
  assert.equal(res2.recovered, true);
  const card2 = byClass(host2.host, "hc-canvas-card")[0];
  assert.equal(card2.getAttribute("data-status"), "recovery");
  assert.equal(byClass(card2, "hc-canvas-answer")[0].textContent, runtime.RECOVERY_PROMPT);
  assert.equal(findAll(card2, (n) => n.localName === "button").length, 0);
  assert.equal(byClass(card2, "hc-canvas-progress").length, 0);
  canvas.dispose();
  canvas2.dispose();
});

test("DOM: mark highlights its anchor; quiet mounts nothing; clear/dispose release everything", () => {
  const { host } = makeHost();
  const { adapters, calls } = makeAdapters();
  const canvas = runtime.createCanvas(host, adapters);

  const mark = canvas.accept(
    update({
      rev: 1,
      final: true,
      plan: { v: 1, mode: "mark", answer: "Deletion happens here.", anchor: "o20", basis: "source", parts: [] },
      variants: [],
    })
  );
  assert.equal(mark.accepted, true);
  assert.equal(calls.source[calls.source.length - 1].meta.kind, "mark");
  assert.deepEqual(calls.source[calls.source.length - 1].sourceIds, ["o20"]);
  let card = byClass(host, "hc-canvas-card")[0];
  assert.match(byClass(card, "hc-canvas-source-note")[0].textContent, /o20/);
  assert.equal(byClass(card, "hc-canvas-controls").length, 0);

  // new request: quiet emits no visible content
  const quiet = canvas.accept(
    update({
      request_id: "r2",
      scene_id: "s2",
      rev: 1,
      final: true,
      plan: { v: 1, mode: "quiet", answer: "", anchor: "", basis: "source", parts: [] },
      variants: [],
    })
  );
  assert.equal(quiet.accepted, true);
  assert.equal(byClass(host, "hc-canvas-card").length, 0);

  // clear empties the root and clears highlights
  canvas.accept(
    update({ request_id: "r3", scene_id: "s3", rev: 1, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  assert.equal(byClass(host, "hc-canvas-card").length, 1);
  const before = calls.source.length;
  canvas.clear();
  assert.equal(byClass(host, "hc-canvas-card").length, 0);
  assert.deepEqual(calls.source[before].sourceIds, []);
  assert.equal(calls.source[before].partId, null);
  assert.equal(canvas.getState().activeSceneId, null);
  assert.equal(canvas.accept(clone(initialFixture.input)).accepted, true);

  canvas.dispose();
  assert.equal(host.children.length, 0);
  const afterDispose = canvas.accept(clone(initialFixture.input));
  assert.equal(afterDispose.accepted, false);
  assert.equal(afterDispose.reason, "disposed");
});

test("UMD: browser script tag exposes globalThis.HoneycombCanvasRuntime", () => {
  const vm = require("node:vm");
  const contractSrc = fs.readFileSync(path.join(root, "canvas_contract.js"), "utf8");
  const runtimeSrc = fs.readFileSync(path.join(root, "canvas_runtime.js"), "utf8");
  const sandbox = {};
  sandbox.globalThis = sandbox;
  vm.createContext(sandbox);
  vm.runInContext(contractSrc, sandbox);
  vm.runInContext(runtimeSrc, sandbox);
  assert.equal(typeof sandbox.HoneycombContract.validateSceneUpdate, "function");
  assert.equal(typeof sandbox.HoneycombCanvasRuntime.createCanvas, "function");
  assert.equal(typeof sandbox.HoneycombCanvasRuntime.sanitizeSvg, "function");
  const state = sandbox.HoneycombCanvasRuntime.createRuntimeState();
  assert.equal(state.activeRequestId, null);
});

test("DOM: honors reduced motion via adapter", () => {
  const { host } = makeHost();
  const { adapters } = makeAdapters({ prefersReducedMotion: () => true });
  const canvas = runtime.createCanvas(host, adapters);
  canvas.accept(
    update({ rev: 1, final: true, plan: plan(), variants: [variant("wide", SVG_WIDE)] })
  );
  const rootEl = canvas.getElement();
  assert.equal(rootEl.getAttribute("data-reduced-motion"), "true");
  assert.ok(rootEl.classList.contains("hc-reduced-motion"));
  const card = byClass(host, "hc-canvas-card")[0];
  assert.ok(card.classList.contains("hc-reduced-motion"));
  canvas.dispose();
});

