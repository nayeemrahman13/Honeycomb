import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..", "..");
const require = createRequire(import.meta.url);
const rt = require(path.join(root, "lesson_runtime.js"));
const contract = require(path.join(root, "lesson_contract.js"));

const flagshipDir = path.join(root, "fixtures", "canvas", "lesson", "flagship");

function baseLesson() {
  return {
    v: 2,
    subject: "Test lesson",
    depth: "relationship",
    anchor: "o1",
    beats: [
      {
        id: "b1", caption: "Recognize this.", basis: "source", sources: ["o1"],
        elements: [
          { t: "text", id: "w1", text: "Hydrogen bonding", mark: "underline" },
          { t: "node", id: "n1", label: "O", shape: "circle" },
        ],
      },
      {
        id: "b2", caption: "Rotate to align.", basis: "illustration",
        elements: [
          { t: "node", id: "n2", label: "H", shape: "pill" },
          { t: "path", id: "g1", d: "M 60 60 L 120 60 Z", rotate: "angle" },
          { t: "note", target: "g1", text: "Schematic only.", style: "margin" },
        ],
        interaction: {
          kind: "drag", id: "x1", prompt: "Rotate the molecule.",
          param: "angle", min: 0, max: 360, step: 5, unit: "°",
          readouts: [{ label: "aligned", expr: "angle >= 140 && angle <= 220" }],
        },
      },
    ],
    claims: [{ beat: "b1", text: "From the page.", basis: "source", sources: ["o1"] }],
    expandable: ["More"],
  };
}

function envelope(lesson, rev, phase, final) {
  return { v: 2, request_id: "r1", lesson_id: "l1", rev, phase, final, lesson };
}

const OPTS = { sourceIds: ["o1"], verifiedCrop: true };

/* ====================== applyLessonUpdate ====================== */

test("accepts progressive snapshots and preserves learner state across revisions", () => {
  const lesson = baseLesson();
  const state = rt.createLessonState();
  const first = rt.applyLessonUpdate(state, envelope(lesson, 1, "preview", false), OPTS);
  assert.equal(first.accepted, true);
  assert.equal(first.final, false);
  // Learner drags the molecule before the stream finishes.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "angle", value: 180 });
  // Later revision arrives: the drag position must survive.
  const second = rt.applyLessonUpdate(
    state,
    envelope(lesson, 2, "complete", true),
    OPTS
  );
  assert.equal(second.accepted, true);
  assert.equal(second.final, true);
  const ls = state.lessons["l1"];
  assert.equal(ls.params.angle, 180);
  const view = rt.computeView(ls);
  assert.equal(view.params.angle, 180);
  assert.equal(view.readouts.x1[0].value, "1");
});

test("an interrupted stream can finalize its last drawing as partial without losing learner state", () => {
  const lesson = baseLesson();
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "preview", false), OPTS).accepted, true);
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "angle", value: 180 });
  const ls = state.lessons["l1"];
  const res = rt.applyLessonUpdate(state, envelope(ls.lesson, ls.rev + 1, "partial", true), OPTS);
  assert.equal(res.accepted, true);
  assert.equal(res.final, true);
  assert.equal(state.lessons["l1"].phase, "partial");
  assert.equal(state.lessons["l1"].params.angle, 180);
});

test("matrix and node labels render in full, never clipped", () => {
  const lesson = baseLesson();
  const longNode = "Decoder attends to the encoder context for every new token here";
  lesson.beats[0].elements = [
    { t: "node", id: "n1", label: longNode, shape: "box" },
    { t: "matrix", id: "m1", rows: ["The", "animal", "because"], cols: ["The", "animal", "because"],
      marks: [{ r: 2, c: 1, kind: "on" }] },
  ];
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const out = rt.renderBeatSvg(lesson.beats[0], rt.computeView(state.lessons["l1"]), {});
  const text = out.svg.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
  for (const word of longNode.split(" ")) assert.ok(text.includes(word), word);
  assert.equal((out.svg.match(/>because</g) || []).length, 2);
});

test("a drag opens at its declared start, else mid-range on a step", () => {
  const lesson = baseLesson();
  let state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  assert.equal(state.lessons["l1"].params.angle, 180);
  lesson.beats[1].interaction.max = 350;
  lesson.beats[1].interaction.start = 90;
  state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  assert.equal(state.lessons["l1"].params.angle, 90);
  delete lesson.beats[1].interaction.start;
  lesson.beats[1].interaction.max = 345;
  state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  assert.equal(state.lessons["l1"].params.angle % 5, 0);
});

test("paths drawn in model coordinates land in their own row and fit the board", () => {
  const lesson = baseLesson();
  lesson.beats[1].elements = [
    { t: "text", id: "w2", text: "Above the drawing" },
    { t: "path", id: "g1", d: "M 0 0 L 480 0 L 480 300 Z" },
  ];
  delete lesson.beats[1].interaction;
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const out = rt.renderBeatSvg(lesson.beats[1], rt.computeView(state.lessons["l1"]), {});
  const m = out.svg.match(/translate\(([-\d.]+) ([-\d.]+)\) scale\(([\d.]+)\)/);
  assert.ok(m, out.svg);
  assert.ok(Number(m[2]) > 20, "path starts below the text row");
  assert.ok(Number(m[3]) * 480 <= out.width, "path scaled to the board");
  assert.ok(out.height >= Number(m[2]) + Number(m[3]) * 300);
});

test("rejects stale revisions and superseding lessons with rev != 1", () => {
  const lesson = baseLesson();
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 2, "partial", false), OPTS).accepted, true);
  // Same lesson, lower/equal rev: stale.
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 2, "partial", false), OPTS).reason, "stale");
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "preview", false), OPTS).reason, "stale");
  // A different lesson_id arriving at rev 3 (not 1) is superseded debris.
  const other = envelope(baseLesson(), 3, "partial", false);
  other.lesson_id = "l2";
  assert.equal(rt.applyLessonUpdate(state, other, OPTS).reason, "superseded");
});

test("invalid updates are rejected without disturbing mounted state", () => {
  const lesson = baseLesson();
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "preview", false), OPTS);
  const bad = envelope(JSON.parse(JSON.stringify(lesson)), 2, "complete", false);
  bad.lesson.beats[1].interaction.readouts[0].expr = "sneaky(1)";
  const res = rt.applyLessonUpdate(state, bad, OPTS);
  assert.equal(res.accepted, false);
  assert.equal(state.lessons["l1"].rev, 1);
});

/* ====================== interactions ====================== */

test("select options are alternatives: previous reveals retire", () => {
  const lesson = baseLesson();
  delete lesson.beats[1].elements[1].rotate; // angle is no longer declared
  lesson.beats[1].interaction = {
    kind: "select", id: "x1", prompt: "Pick.",
    options: [
      { value: "a", label: "A", reveal: ["n2"] },
      { value: "b", label: "B", reveal: ["g1"] },
    ],
  };
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS);
  const ls = state.lessons["l1"];
  let view = rt.computeView(ls);
  assert.equal(view.visible.n2, undefined); // reveal-gated until chosen
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 0 });
  view = rt.computeView(ls);
  assert.ok(view.visible.n2);
  assert.equal(view.visible.g1, undefined);
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 1 });
  view = rt.computeView(ls);
  assert.equal(view.visible.n2, undefined); // retired with the option
  assert.ok(view.visible.g1);
});

test("steps are cumulative: earlier work stays visible while walking", () => {
  const lesson = baseLesson();
  delete lesson.beats[1].elements[1].rotate; // angle is no longer declared
  lesson.beats[1].elements.push({ t: "text", id: "w9", text: "step 3 text" });
  lesson.beats[1].interaction = {
    kind: "step", id: "x1", prompt: "Walk.",
    steps: [
      { label: "one", reveal: ["n2"], highlight: ["w1"] },
      { label: "two", reveal: ["g1"], highlight: ["n2"] },
      { label: "three", reveal: ["w9"], highlight: ["g1"] },
    ],
  };
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS);
  const ls = state.lessons["l1"];
  rt.reduceLessonEvent(state, { type: "step", lessonId: "l1", interactionId: "x1", index: 1 });
  let view = rt.computeView(ls);
  assert.ok(view.visible.n2 && view.visible.g1, "steps 1..2 both revealed");
  assert.equal(view.visible.w9, undefined);
  assert.ok(view.highlighted.n2, "current step highlight only");
  assert.equal(view.highlighted.w1, undefined);
  // Back to step 0: replay from the start — nothing later stays visible.
  rt.reduceLessonEvent(state, { type: "step", lessonId: "l1", interactionId: "x1", index: 0 });
  view = rt.computeView(ls);
  assert.ok(view.visible.n2);
  assert.equal(view.visible.g1, undefined);
});

test("drag quantizes to the declared step and clamps to range", () => {
  const lesson = baseLesson();
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS);
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "angle", value: 187 });
  assert.equal(state.lessons["l1"].params.angle, 185); // quantized to 5
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "angle", value: 99999 });
  assert.equal(state.lessons["l1"].params.angle, 360); // clamped
});

/* ====================== rendering (pure) ====================== */

test("renderBeatSvg composes every element kind into bounded SVG", () => {
  const lesson = baseLesson();
  lesson.beats[0].elements.push(
    { t: "equation", id: "e1", expression: "2x + 3 = 11", highlight: ["+ 3"] },
    {
      t: "plot", id: "p1",
      x: { min: 0, max: 60 }, y: { min: 0, max: 160 },
      curves: [{ expr: "140 - 2*x", label: "demand" }],
      hlines: [{ at: "60", label: "ceiling" }],
    },
    { t: "matrix", id: "m1", rows: ["a", "b"], cols: ["a", "b"], marks: [{ r: 0, c: 1, kind: "off" }] },
    { t: "sequence", id: "s1", items: [{ label: "tok1" }, { label: "tok2", sub: "pron" }], emphasis: [0] },
    { t: "link", from: "n1", to: "n2", style: "arc", label: "joins" }
  );
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS);
  const view = rt.computeView(state.lessons["l1"]);
  const out = rt.renderBeatSvg(lesson.beats[0], view, {});
  assert.ok(out.svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg"'));
  assert.ok(out.svg.includes('data-beat-id="b1"'));
  assert.ok(out.svg.includes("<title>"));
  for (const marker of ["hc-hand", "text-anchor=\"middle\"", "rx=\"13\"", "stroke-dasharray"]) {
    assert.ok(out.svg.includes(marker), "expected " + marker);
  }
  assert.ok(out.height > 100 && out.height < 800, "bounded height, got " + out.height);
  // No scriptable markup ever.
  assert.ok(!out.svg.includes("<script"));
  assert.ok(!out.svg.includes("onload"));
});

test("measureLesson produces solver-ready card bounds", () => {
  const lesson = baseLesson();
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS);
  const view = rt.computeView(state.lessons["l1"]);
  const sizes = rt.measureLesson(lesson, view, {});
  assert.equal(sizes.width, 400);
  assert.equal(sizes.beats.length, 2);
  assert.ok(sizes.height > 200 && sizes.height < 1600);
  for (const b of sizes.beats) {
    assert.ok(b.width > 100 && b.height > 40);
  }
});

/* ====================== flagship render + interact ====================== */

const FLAGSHIP = [
  "chemistry_hydrogen_bond.json",
  "cs_grouped_query_attention.json",
  "econ_price_ceiling.json",
  "english_dramatic_irony.json",
  "algebra_balance_scale.json",
];

test("all five flagship lessons render through the same engine and answer their experiment", () => {
  for (const name of FLAGSHIP) {
    const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, name), "utf8"));
    const lesson = doc.input;
    const state = rt.createLessonState();
    // Progressive: preview first, then the complete snapshot.
    const preview = envelope(Object.assign({}, lesson, { beats: lesson.beats.slice(0, 1) }), 1, "preview", false);
    const complete = envelope(lesson, 2, "complete", true);
    assert.equal(rt.applyLessonUpdate(state, preview, { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true, name);
    assert.equal(rt.applyLessonUpdate(state, complete, { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true, name);
    const ls = state.lessons["l1"];
    let view = rt.computeView(ls);
    let svgTotal = 0;
    for (const beat of lesson.beats) {
      const out = rt.renderBeatSvg(beat, view, {});
      assert.ok(out.svg.length > 200, name + " beat " + beat.id + " rendered no content");
      assert.ok(!out.svg.includes("<script"), name + " emitted scriptable markup");
      svgTotal += out.svg.length;
    }
    // Drive the one interaction and check the teaching outcome.
    const inter = lesson.beats.map((b) => b.interaction).filter(Boolean)[0];
    assert.ok(inter, name + " has no interaction");
    if (inter.kind === "drag" || inter.kind === "value") {
      const target = name.startsWith("econ") ? 60 : name.startsWith("cs_") ? 8 : 180;
      rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: inter.id, param: inter.param, value: target });
      view = rt.computeView(ls);
      const rows = view.readouts[inter.id];
      assert.ok(rows && rows.length, name + " produced no readouts");
      if (name.startsWith("econ")) {
        assert.deepEqual(rows.map((r) => r.value), ["40", "20", "20"]);
      }
      if (name.startsWith("cs_")) {
        assert.deepEqual(rows.map((r) => r.value), ["512", "1"]);
      }
      if (name.startsWith("chemistry")) {
        assert.equal(rows[0].value, "1"); // favorable at 180°
      }
    } else {
      rt.reduceLessonEvent(state, { type: "step", lessonId: "l1", interactionId: inter.id, index: inter.steps.length - 1 });
      view = rt.computeView(ls);
      assert.ok(Object.keys(view.visible).length > 3, name + " revealed nothing on final step");
    }
    assert.ok(svgTotal > 1500, name + " rendered too little");
  }
});

test("flagship GQA switching recomputes visible link groups", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention.json"), "utf8"));
  const lesson = doc.input;
  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true });
  const ls = state.lessons["l1"];
  const links = (view) => Object.keys(view.visible).filter((id) => /^q\d$/.test(id) === false && id.startsWith("q") === false && (id.startsWith("kv") || id.startsWith("k")));
  // Default kv = 2 (first option): kv2 nodes and links visible, others hidden.
  let view = rt.computeView(ls);
  assert.ok(view.visible.k1 && view.visible.k2, "default kv=2 group visible");
  assert.equal(view.visible.kv1, undefined);
  // Switch to 8: only the kv8 group shows.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "kv", value: 8 });
  view = rt.computeView(ls);
  assert.equal(view.visible.k1, undefined);
  assert.equal(view.visible.k2, undefined);
  assert.ok(view.visible.kv8_1 && view.visible.kv8_8);
});

test("linked nodes have trace targets and separate label and wire geometry", () => {
  const lesson = baseLesson();
  lesson.beats[0].elements = [
    { t: "node", id: "n1", label: "word", shape: "circle" },
    { t: "node", id: "n3", label: "context", shape: "box" },
    { t: "link", from: "n1", to: "n3", label: "attends to", style: "arrow" },
  ];
  const state = rt.createLessonState();
  assert.ok(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted);
  const {svg} = rt.renderBeatSvg(lesson.beats[0], rt.computeView(state.lessons.l1), {});
  assert.equal((svg.match(/data-node=/g) || []).length, 2);
  assert.equal((svg.match(/data-from="n1" data-to="n3"/g) || []).length, 2);
  assert.match(svg, /aria-label="Trace context"/);
  assert.match(svg, />attends to</);
});

test("direct ink stays in the nearest contrast-checked margin and avoids the selection", () => {
  const anchor = { x: 100, y: 230, w: 150, h: 42 };
  const light = { x: 300, y: 60, w: 520, h: 710, tone: "light" };
  const dark = { x: 50, y: 340, w: 820, h: 420, tone: "dark" };
  const surface = { anchor, zones: [light, dark] };
  const first = rt.inkPlacement(surface, 448, 300, []);
  assert.equal(first.tone, "dark");
  assert.ok(first.y >= dark.y && first.y + 300 <= dark.y + dark.h);
  const origin = { x:first.x, bottom:first.y + 300 };
  const next = rt.inkPlacement(surface, 448, 220, [], origin);
  assert.equal(next.y + 220, origin.bottom);
  assert.equal(rt.inkPlacement({anchor,zones:[light]},448,300,[]).tone, "light");
  assert.equal(rt.inkPlacement(surface,448,300,[{x:0,y:0,w:900,h:800}]),null);
  assert.equal(rt.inkPlacement({ anchor, zones: [{...light,tone:"unknown"}] },448,300,[]),null);
  assert.equal(rt.inkPlacement(surface,448,900,[]),null);
  assert.equal(rt.inkPlacement(null,448,250,[]),null);
});

test("ink fit narrows the board before falling back, and reaches distant margins for tiny selections", () => {
  // A 375px clear margin rejects the 448 board but accepts 360.
  const anchor = { x: 40, y: 100, w: 120, h: 30 };
  const narrow = { x: 200, y: 40, w: 375, h: 700, tone: "dark" };
  const sizes = rt.INK_WIDTHS.map((w) => ({ width: w, height: 300 }));
  const fit = rt.chooseInkPlacement({ anchor, zones: [narrow] }, sizes, []);
  assert.equal(fit.width, 360);
  assert.equal(fit.pass, 0);
  assert.ok(fit.x + fit.width <= narrow.x + narrow.w);
  assert.deepEqual(fit.diag.tried.map((t) => t.ok), [false, false, true]);

  // A tiny selection (max reach = 15 + 280 = 295px) with the only clear
  // margin 500px away: pass 0 rejects on distance, pass 1 allows it.
  const tiny = { x: 40, y: 100, w: 30, h: 20 };
  const far = { x: 40, y: 700, w: 600, h: 400, tone: "light" };
  const farFit = rt.chooseInkPlacement({ anchor: tiny, zones: [far] }, sizes, []);
  assert.equal(farFit.pass, 1);
  assert.equal(farFit.width, 448);
  assert.equal(farFit.tone, "light");

  // No verified tone zone fits at any width: caller falls back to the panel.
  const busy = rt.chooseInkPlacement({ anchor, zones: [{ ...narrow, w: 300 }] }, sizes, []);
  assert.equal(busy.diag.chosen, null);
  assert.equal(busy.width, undefined);
});

/* ====================== Editorial fixes (Codex r3 / Cursor review) ====================== */

function editorialLesson(beat) {
  const lesson = baseLesson();
  lesson.beats[1] = Object.assign({ id: "b2", caption: "Try it.", basis: "illustration" }, beat);
  return lesson;
}

test("step snapping is relative to min and free of floating-point noise", () => {
  // min −1.9, step 0.2, start 0.1: the grid is −1.9, −1.7, …, 0.1, 0.3, 0.5, 0.7 …
  assert.equal(rt.snapToStep(0.1 + 0.2, -1.9, 1.9, 0.2), 0.3);
  assert.equal(rt.snapToStep(0.30000000000000004, -1.9, 1.9, 0.2), 0.3);
  assert.equal(rt.snapToStep(0.7, -1.9, 1.9, 0.2), 0.7);
  assert.equal(rt.snapToStep(0.5, -1.9, 1.9, 0.2), 0.5);
  // An exact half-step rounds up despite binary noise: 0.15/0.1 is 1.4999…8.
  assert.equal(rt.snapToStep(0.15, 0, 1, 0.1), 0.2);
  assert.equal(rt.snapToStep(0.149, 0, 1, 0.1), 0.1);
  const lesson = editorialLesson({
    elements: [{ t: "text", id: "w2", text: "Move the point." }],
    interaction: {
      kind: "drag", id: "d1", prompt: "Drag.", param: "p",
      min: -1.9, max: 1.9, step: 0.2, start: 0.1,
      readouts: [{ label: "Slope", expr: "2*p" }],
    },
  });
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  assert.equal(state.lessons.l1.params.p, 0.1);
  // ArrowRight from 0.1 must give 0.3 (slope 0.6), never 0.4 or 0.5.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "p", value: 0.1 + 0.2 });
  assert.equal(state.lessons.l1.params.p, 0.3);
  assert.equal(rt.computeView(state.lessons.l1).readouts.d1[0].value, "0.6");
  // Dragging to 0.7 must give 0.7 (slope 1.4), not 0.6/0.8.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "p", value: 0.7 });
  assert.equal(state.lessons.l1.params.p, 0.7);
  assert.equal(rt.computeView(state.lessons.l1).readouts.d1[0].value, "1.4");
});

test("editorial plot draws guides, distinct invariant curve inks, and suppresses off-frame points", () => {
  const lesson = editorialLesson({
    elements: [{
      t: "plot", id: "p1",
      x: { min: 0, max: 10, label: "quantity" }, y: { min: 0, max: 100, label: "price" },
      curves: [{ expr: "80 - 4*x", label: "demand" }, { expr: "10 + 4*x", label: "supply" }],
      vlines: [{ at: "5", label: "Qd" }],
      hlines: [{ at: "40", label: "ceiling" }],
      points: [{ x: "2", y: "200", label: "out" }],
    }],
  });
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const out = rt.renderBeatSvg(lesson.beats[1], rt.computeView(state.lessons.l1), { editorial: true, cardWidth: 400 });
  assert.equal((out.svg.match(/data-guide="v"/g) || []).length, 1);
  assert.equal((out.svg.match(/data-guide="h"/g) || []).length, 1);
  assert.match(out.svg, />Qd</);
  assert.match(out.svg, />ceiling</);
  // Two invariant curves get two different inks (ink then amber), with matching legend swatches.
  assert.ok(out.svg.includes('stroke="var(--ed-ink, #232321)"'));
  assert.ok(out.svg.includes('stroke="var(--ed-amber, #995405)"'));
  assert.ok(out.svg.includes(">demand<") && out.svg.includes(">supply<"));
  // A point at y = 200 lies outside y ∈ [0, 100]: it is suppressed, never pinned to the frame.
  assert.ok(!out.svg.includes(">out<"));
  assert.ok(!out.svg.includes('r="4"'));
});

test("editorial drag binding is exact and an off-frame handle keeps the slider without a false mark", () => {
  const lesson = editorialLesson({
    elements: [{
      t: "plot", id: "p1",
      x: { min: 0, max: 1.25, label: "x" }, y: { min: -1, max: 5, label: "y" },
      curves: [{ expr: "4*x", label: "line" }],
      points: [{ x: "p", y: "4*p" }],
    }],
    interaction: {
      kind: "drag", id: "d1", prompt: "Move p.", param: "p",
      min: -0.5, max: 2, step: 0.1, start: 0.5,
      readouts: [{ label: "y", expr: "4*p" }],
    },
  });
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const ls = state.lessons.l1;
  let svg = rt.renderBeatSvg(lesson.beats[1], rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  assert.ok(svg.includes('class="hc-handle"'), "in-frame point is the draggable handle");
  assert.ok(svg.includes('role="slider"'));
  // End → p = 2 → y = 8, outside y ∈ [−1, 5]: no handle mark at a false coordinate,
  // but the SVG stays a slider so arrow keys and the range fallback still work.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "p", value: 2 });
  svg = rt.renderBeatSvg(lesson.beats[1], rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  assert.ok(!svg.includes('class="hc-handle"'));
  assert.ok(svg.includes('role="slider"'));
  assert.match(svg, /aria-valuenow="2"/);
  // A different expression ("p+0") is not the declared parameter: no binding.
  lesson.beats[1].elements[0].points = [{ x: "p+0", y: "4*p" }];
  const state2 = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state2, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const svg2 = rt.renderBeatSvg(lesson.beats[1], rt.computeView(state2.lessons.l1), { editorial: true, cardWidth: 400 }).svg;
  assert.ok(!svg2.includes('role="slider"'));
});

test("an off-grid maximum resolves to the last legal step everywhere", () => {
  assert.equal(rt.stepGridMax(0, 1, 0.4), 0.8);
  assert.equal(rt.stepGridMax(0, 1, 0.3), 0.9);
  assert.equal(rt.stepGridMax(-1.9, 1.9, 0.2), 1.9);
  assert.equal(rt.snapToStep(1, 0, 1, 0.4), 0.8);
  assert.equal(rt.snapToStep(1, 0, 1, 0.3), 0.9);
  assert.equal(rt.snapToStep(0.9, 0, 1, 0.3), 0.9);
  const lesson = editorialLesson({
    elements: [{
      t: "plot", id: "p1",
      x: { min: 0, max: 1.2, label: "x" }, y: { min: 0, max: 3, label: "y" },
      curves: [{ expr: "2*x", label: "slope" }],
      points: [{ x: "p", y: "2*p" }],
    }],
    interaction: {
      kind: "drag", id: "d1", prompt: "Drag.", param: "p",
      min: 0, max: 1, step: 0.4, start: 0,
      readouts: [{ label: "Slope", expr: "2*p" }],
    },
  });
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const ls = state.lessons.l1;
  // End dispatches the declared max (1): the reducer must land on 0.8, not 1.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "p", value: 1 });
  assert.equal(ls.params.p, 0.8);
  assert.equal(rt.computeView(ls).readouts.d1[0].value, "1.6");
  const svg = rt.renderBeatSvg(lesson.beats[1], rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  assert.match(svg, /aria-valuemax="0\.8"/);
  assert.match(svg, /data-hc-plot-max="0\.8"/);
  assert.match(svg, /aria-valuenow="0\.8"/);
});

test("editorial guide and point labels are placed clear of each other", () => {
  const measure = (t, size) => Math.ceil(String(t).length * size * 0.55);
  const lesson = editorialLesson({
    elements: [{
      t: "plot", id: "p1",
      x: { min: 0, max: 10, label: "quantity" }, y: { min: 0, max: 100, label: "price" },
      curves: [{ expr: "60", label: "demand" }],
      hlines: [{ at: "60", label: "ceiling" }],
      points: [{ x: "5", y: "60", label: "equilibrium $80" }],
    }],
  });
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const svg = rt.renderBeatSvg(lesson.beats[1], rt.computeView(state.lessons.l1), { editorial: true, cardWidth: 400, measure }).svg;
  function labelBox(text) {
    const m = svg.match(new RegExp('<text data-role="axis"[^>]*x="([-\\d.]+)" y="([-\\d.]+)"(?: text-anchor="(end|start)")?[^>]*>' + text + "<"));
    assert.ok(m, "missing label " + text);
    const size = 15, w = measure(text, size);
    const x = Number(m[1]), y = Number(m[2]);
    return { x: m[3] === "end" ? x - w : x, y: y - size + 2, w, h: size };
  }
  const a = labelBox("ceiling"), b = labelBox("equilibrium \\$80");
  const overlap = a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
  assert.equal(overlap, false, "labels overlap: " + JSON.stringify([a, b]));
  // Each measured label sits on a paper backing so a dashed guide stroke
  // never strikes through the words.
  assert.ok(svg.includes('fill="var(--ed-paper, #fffefa)"'), "labels need a paper backing");
  assert.equal((svg.match(/fill="var\(--ed-paper, #fffefa\)"/g) || []).length >= 2, true);
  // Guide labels + backings paint AFTER the curves so a curve never cuts
  // through the words.
  const curvesAt = svg.indexOf('stroke-linecap="round">');
  const guideLabelAt = svg.indexOf("data-guide-label");
  assert.ok(curvesAt > 0 && guideLabelAt > curvesAt, "guide labels must paint above the curves");
});

test("flagship price-ceiling labels never overlap each other across slider positions", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "econ_price_ceiling.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const beat = doc.input.beats.find((b) => b.elements.some((e) => e.t === "plot"));
  const ip = doc.input.beats.map((b) => b.interaction).find(Boolean);
  for (const P of [0, 25, 55, 60, 70, 75, 85, 100, 115, 120, 125, 130, 135]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: ip.id, param: ip.param, value: P });
    const svg = rt.renderBeatSvg(beat, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
    const labels = [];
    for (const m of svg.matchAll(/<text data-role="axis"[^>]*\sx="([-\d.]+)"\s+y="([-\d.]+)"([^>]*)>([^<]+)<\/text>/g)) {
      const size = 15, w = Math.ceil(m[4].length * size * 0.56);
      const x = Number(m[1]), y = Number(m[2]);
      labels.push({ t: m[4], x: /text-anchor="end"/.test(m[3]) ? x - w : x, y: y - size + 2, w, h: size });
    }
    assert.ok(labels.length >= 4, "expected plot labels at P=" + P);
    for (let i = 0; i < labels.length; i++) {
      for (let j = i + 1; j < labels.length; j++) {
        const a = labels[i], b = labels[j];
        const hit = a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y;
        assert.equal(hit, false, `labels overlap at P=${P}: ${a.t} vs ${b.t}`);
      }
    }
  }
});

test("links to nodes declared in another beat still draw (GQA query row)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const beatWires = (kv) => {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "kv", value: kv });
    const view = rt.computeView(ls);
    return doc.input.beats.map((b) => (rt.renderBeatSvg(b, view, {}).svg.match(/class="hc-wire"/g) || []).length);
  };
  // The query nodes live in beat 1 only; the later KV beats' links still draw.
  assert.deepEqual(beatWires(2), [0, 0, 8, 0, 0]);
  assert.deepEqual(beatWires(8), [0, 0, 0, 8, 0]);
  assert.deepEqual(beatWires(1), [0, 0, 0, 0, 8]);
  // A beat whose nodes are ALL hidden by `when` renders nothing — no orphan
  // nodes and no empty network group reserving blank space.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "kv", value: 2 });
  const view = rt.computeView(ls);
  const hiddenBeat = rt.renderBeatSvg(doc.input.beats[4], view, {}).svg;
  assert.ok(!hiddenBeat.includes("data-node="), "no orphan nodes");
  assert.ok(!hiddenBeat.includes('<g font-family="'), "no empty network group");
});

test("conditional notes without ids respect when (never both branches at once)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "econ_price_ceiling.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const beat = doc.input.beats.find((b) => (b.elements || []).some((e) => e.t === "note" && e.when && !e.id));
  assert.ok(beat, "fixture should contain id-less conditional notes");
  const render = (P) => {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "P", value: P });
    return rt.renderBeatSvg(beat, rt.computeView(ls), {}).svg;
  };
  const low = render(60), high = render(100);
  assert.ok(low.includes("Ceiling binds") && !low.includes("Not binding"), "only the binding note at P=60");
  assert.ok(high.includes("Not binding") && !high.includes("Ceiling binds"), "only the not-binding note at P=100");
});

test("a painted footprint that would not fit the zone is rejected before pinning", () => {
  // A 474px-tall zone fits a 448x462 board but not the 320x499 card the
  // legacy renderer actually paints: the painted size must fail validation.
  const anchor = { x: 40, y: 100, w: 120, h: 30 };
  const zone = { x: 519, y: 45, w: 495, h: 474, tone: "dark" };
  const surface = { anchor, zones: [zone] };
  assert.ok(rt.inkPlacement(surface, 448, 462, [], undefined, Infinity), "448x462 fits");
  assert.equal(rt.inkPlacement(surface, 320, 499, [], undefined, Infinity), null, "320x499 must not fit");
});
