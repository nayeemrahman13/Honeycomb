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

test("structured table elements validate and render as a readable row-column table", () => {
  const lesson = baseLesson();
  lesson.beats[0].elements = [{
    t: "table", id: "sourceTable", title: "Circled table",
    header: ["Metric", "2023", "2024"],
    rows: [["Revenue", "120", "150"], ["Cost", "80", "92"]],
  }];
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const out = rt.renderBeatSvg(lesson.beats[0], rt.computeView(state.lessons["l1"]), {});
  assert.ok(out.svg.includes("Circled table"));
  assert.ok(out.svg.includes("Revenue"));
  assert.ok(out.svg.includes("2024"));
  assert.ok(out.svg.includes("<rect"));
  assert.equal(out.height % 4, 0);
});

test("table rows must be rectangular", () => {
  const lesson = baseLesson();
  lesson.beats[0].elements = [{
    t: "table", id: "sourceTable", header: ["Metric", "2024"], rows: [["Revenue"]],
  }];
  const chk = contract.validateLessonUpdate(envelope(lesson, 1, "complete", true), ["o1"], true);
  assert.equal(chk.ok, false);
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

test("select options are alternatives: the opening is option 0, later choices retire earlier reveals", () => {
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
  // The opening state is option 0 — the same state returning to the start
  // (clicking option 0) produces.
  assert.ok(view.visible.n2, "option 0's reveal is applied at the opening");
  assert.equal(view.visible.g1, undefined);
  assert.deepEqual(ls.interactions.x1, { kind: "select", index: 0 });
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 1 });
  view = rt.computeView(ls);
  assert.equal(view.visible.n2, undefined); // retired with the option
  assert.ok(view.visible.g1);
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 0 });
  view = rt.computeView(ls);
  assert.ok(view.visible.n2, "returning to option 0 restores the opening");
  assert.equal(view.visible.g1, undefined);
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
  // A 375px clear margin rejects 520/460/400 boards (need w+8) and accepts 340.
  const anchor = { x: 40, y: 100, w: 120, h: 30 };
  const narrow = { x: 200, y: 40, w: 375, h: 700, tone: "dark" };
  const sizes = rt.INK_WIDTHS.map((w) => ({ width: w, height: 300 }));
  const fit = rt.chooseInkPlacement({ anchor, zones: [narrow] }, sizes, []);
  assert.equal(fit.width, 340);
  assert.equal(fit.pass, 0);
  assert.ok(fit.x + fit.width <= narrow.x + narrow.w);
  assert.deepEqual(fit.diag.tried.map((t) => t.ok), [false, false, false, true]);

  // A tiny selection (max reach = 15 + 280 = 295px) with the only clear
  // margin 500px away: pass 0 rejects on distance, pass 1 allows it.
  const tiny = { x: 40, y: 100, w: 30, h: 20 };
  const far = { x: 40, y: 700, w: 600, h: 400, tone: "light" };
  const farFit = rt.chooseInkPlacement({ anchor: tiny, zones: [far] }, sizes, []);
  assert.equal(farFit.pass, 1);
  assert.equal(farFit.width, 520);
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

/* ====================== focused drawing (Editorial, plan phase 1) ====================== */

test("the focused Try-it step shows every wire its control drives (GQA)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  // The Try-it step owns the control; its wires live in LATER beats. The
  // focused drawing must search all received steps for the marks the
  // control's parameter drives.
  for (const kv of [2, 8, 1]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "kv", value: kv });
    const view = rt.computeView(ls);
    const composed = rt.composeFocusedBeat(ls, "b2", view);
    assert.ok(composed, "composed a focused drawing for the Try-it step at kv=" + kv);
    assert.equal(composed.id, "b2", "the focused step keeps its own id and interaction");
    assert.equal(composed.interaction.param, "kv");
    const out = rt.renderBeatSvg(composed, view, { editorial: true, cardWidth: 400 });
    assert.equal((out.svg.match(/class="hc-wire"/g) || []).length, 8, "eight attached wires at kv=" + kv);
    // Unrelated explanations and future answers stay hidden.
    assert.ok(!composed.elements.some((e) => e.id === "w1"), "beat 1 prose stays out");
    assert.ok(!out.svg.includes("GQA:"), "no unrelated explanation in the focused view");
    assert.ok(!out.svg.includes("Watch the cache readout"), "no future beat caption prose");
  }
  // A focused step with no control composes nothing: it renders as before.
  assert.equal(rt.composeFocusedBeat(ls, "b1", rt.computeView(ls)), null);
});

test("the focused drag step carries its plot: guides move with the param and anchors come along", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "econ_price_ceiling.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const guideXs = {};
  for (const P of [60, 80, 100]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "P", value: P });
    const view = rt.computeView(ls);
    const composed = rt.composeFocusedBeat(ls, "b4", view);
    assert.ok(composed, "composed a focused drawing for the drag step at P=" + P);
    assert.equal(composed.interaction.param, "P");
    const svg = rt.renderBeatSvg(composed, view, { editorial: true, cardWidth: 400 }).svg;
    // The plot from the earlier step is in the focused view with its ceiling
    // guides (legal cap and price paid) and both quantity guides.
    assert.ok(svg.includes("data-hc-handle") || svg.includes('data-guide="h"'), "plot present at P=" + P);
    assert.equal((svg.match(/data-guide="v"/g) || []).length, 2, "Qd and Qs guides at P=" + P);
    assert.equal((svg.match(/data-guide="h"/g) || []).length, 2, "legal cap + price paid guides at P=" + P);
    guideXs[P] = [...svg.matchAll(/data-guide="v" d="M([-\d.]+)/g)].map((m) => Number(m[1]));
    // The pass criteria: readouts answer the experiment from the one view.
    const rows = view.readouts.x1;
    if (P === 60) assert.deepEqual(rows.map((r) => r.value), ["40", "20", "20"], "40 wanted, 20 supplied, 20-unit gap");
    if (P === 80) assert.deepEqual(rows.map((r) => r.value), ["30", "30", "0"], "the gap closes at $80");
    if (P === 100) assert.deepEqual(rows.map((r) => r.value), ["30", "30", "0"], "above the cap the market still clears at $80");
  }
  // The quantity guides genuinely move with the ceiling.
  assert.notDeepEqual(guideXs[60], guideXs[100]);
  // The anchored margin note (b3 targets the plot) travels with the plot.
  assert.ok(guideXs[60], "guides recorded");
  const svg60 = rt.renderBeatSvg(rt.composeFocusedBeat(ls, "b4", rt.computeView(ls)), rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  assert.ok(svg60.includes("Equilibrium:"), "the note anchored to the plot comes along");
});

test("a compact partition record expands to one drawing whose wires regroup while queries hold position", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention_compact.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  // The record compiled to ordinary marks and a value control, once per revision.
  const beat = ls.lesson.beats[0];
  assert.equal(beat.interaction.kind, "value");
  assert.equal(beat.interaction.param, "kv");
  assert.deepEqual(beat.interaction.options.map((o) => o.value), [2, 8, 1]);
  assert.equal(beat.elements.filter((e) => e.t === "node").length, 8 + 8 + 2 + 1, "items + every setting's groups");
  // Opens at the declared start with the declared readouts.
  assert.equal(ls.params.kv, 2);
  let view = rt.computeView(ls);
  assert.deepEqual(view.readouts[beat.interaction.id].map((r) => r.value), ["128", "0.25"]);
  const render = () => rt.renderBeatSvg(beat, rt.computeView(ls), { editorial: true, cardWidth: 400 });
  const queryX = (svg) => [...svg.matchAll(/<text x="([-\d.]+)" y="[-\d.]+" text-anchor="middle" font-size="12" font-weight="550"[^>]*>(Q\d)</g)].map((m) => [m[2], m[1]]);
  const base = queryX(render().svg);
  assert.equal(base.length, 8, "all eight queries visible");
  const expected = {
    2: { wires: 8, groups: 2, readouts: ["128", "0.25"] },
    8: { wires: 8, groups: 8, readouts: ["512", "1"] },
    1: { wires: 8, groups: 1, readouts: ["64", "0.125"] },
  };
  for (const kv of [2, 8, 1]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: beat.interaction.id, param: "kv", value: kv });
    const out = render();
    assert.equal((out.svg.match(/class="hc-wire"/g) || []).length, expected[kv].wires, "eight attached wires at kv=" + kv);
    assert.equal((out.svg.match(/data-node="a:g/g) || []).length, expected[kv].groups, "group row at kv=" + kv);
    assert.deepEqual(queryX(out.svg), base, "query heads hold position at kv=" + kv);
    assert.deepEqual(rt.computeView(ls).readouts[beat.interaction.id].map((r) => r.value), expected[kv].readouts);
  }
  // The opening beat owns the relationship AND its control: no later beat is
  // needed for the focused drawing to be complete.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: beat.interaction.id, param: "kv", value: 1 });
  const focused = rt.composeFocusedBeat(ls, "b1", rt.computeView(ls));
  assert.ok(focused, "focused drawing for the opening beat");
  assert.equal((rt.renderBeatSvg(focused, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg.match(/class="hc-wire"/g) || []).length, 8);
  // A later beat's `when` reading the partition's parameter gates normally.
  assert.ok(rt.computeView(ls).visible["anon:#b2:0"], "the kv == 1 note shows at 1");
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: beat.interaction.id, param: "kv", value: 8 });
  assert.equal(rt.computeView(ls).visible["anon:#b2:0"], undefined, "and hides at 8");
});

test("the Drawing interface focuses, changes and accepts around the learner's local choices", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention.json"), "utf8"));
  const state = rt.createLessonState();
  const drawing = rt.createDrawing(state, { sourceIds: doc.source_ids, verifiedCrop: true });
  assert.equal(drawing.accept(envelope(doc.input, 1, "preview", false)).accepted, true);
  // focus(stepId): the Try-it step's view is one complete drawing.
  const before = drawing.focus("b2");
  assert.ok(before && before.beat, "focused view for the Try-it step");
  assert.equal(before.params.kv, 2);
  assert.equal((rt.renderBeatSvg(before.beat, rt.computeView(state.lessons.l1), { editorial: true, cardWidth: 400 }).svg.match(/class="hc-wire"/g) || []).length, 8);
  // change(controlId, value): only dependent marks move; readouts follow.
  const after = drawing.change("x1", 8);
  assert.equal(after.params.kv, 8);
  assert.deepEqual(after.readouts.map((r) => r.value), ["512", "1"]);
  assert.equal((rt.renderBeatSvg(after.beat, rt.computeView(state.lessons.l1), { editorial: true, cardWidth: 400 }).svg.match(/class="hc-wire"/g) || []).length, 8);
  assert.equal(drawing.change("nope", 1), null, "unknown control id");
  // accept(revision): a later revision merges around the learner's choice.
  assert.equal(drawing.accept(envelope(doc.input, 2, "complete", true)).accepted, true);
  const final = drawing.focus("b2");
  assert.equal(final.params.kv, 8, "the learner's edit survives completion");
  assert.deepEqual(final.readouts.map((r) => r.value), ["512", "1"]);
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

/* ====================== wave interference (plan section 2) ====================== */

test("wave interference: sum amplitude 2, √2, 0 across the phase slider; both input waves always drawn", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "wave_interference.json"), "utf8"));
  const lesson = doc.input;
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const b1 = lesson.beats[0];
  // Sampled plot values, straight from the DSL the curves declare.
  const sumExpr = b1.elements.find((e) => e.id === "psum").curves[0].expr;
  const sumAst = contract.compileExpr(sumExpr, { x: true, amp2: true, phase: true }).ast;
  const samplePeak = (params) => {
    let peak = 0;
    for (let i = 0; i <= 400; i++) {
      const v = Math.abs(contract.evalExprSafe(sumAst, { x: i / 400, ...params }));
      if (v > peak) peak = v;
    }
    return peak;
  };
  // Visible SVG output: the changeable curves (blue, stroke-width 3) are
  // wave 2 and the sum; wave 1 is the invariant ink curve (stroke-width 2.4).
  // (Path elements only — the drag knob also carries stroke-width 2.4.)
  const changeablePaths = (svg) =>
    [...svg.matchAll(/<path d="([^"]+)" stroke="[^"]*" stroke-width="3"/g)].map((m) => m[1]);
  const invariantPathCount = (svg) =>
    (svg.match(/<path d="[^"]+" stroke="[^"]*" stroke-width="2\.4"/g) || []).length;
  const yRange = (d) => {
    const nums = d.match(/-?[\d.]+/g).map(Number);
    let lo = Infinity, hi = -Infinity;
    for (let i = 1; i < nums.length; i += 2) {
      if (nums[i] < lo) lo = nums[i];
      if (nums[i] > hi) hi = nums[i];
    }
    return hi - lo;
  };
  const want = { 0: 2, 0.25: Math.SQRT2, 0.5: 0 };
  const readoutWant = { 0: ["2", "0"], 0.25: ["1.4142", "0"], 0.5: ["0", "1"] };
  const sumRanges = {};
  for (const phase of [0, 0.25, 0.5]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "phase", value: phase });
    const view = rt.computeView(ls);
    assert.deepEqual(view.readouts.x1.map((r) => r.value), readoutWant[phase], "readouts at phase " + phase);
    const tol = phase === 0.5 ? 1e-9 : 5e-3;
    assert.ok(Math.abs(samplePeak({ amp2: 1, phase }) - want[phase]) <= tol, "sampled sum amplitude at phase " + phase);
    const svg = rt.renderBeatSvg(b1, view, { editorial: true, cardWidth: 400 }).svg;
    // Cancellation can never be mistaken for disappearance: the input waves
    // stay on the board at every phase, with their legend labels.
    const paths = changeablePaths(svg);
    assert.equal(paths.length, 2, "wave 2 and the sum are the changeable curves");
    assert.equal(invariantPathCount(svg), 1, "wave 1 always drawn");
    for (const label of ["wave 1", "wave 2 (slides)", "wave 1 + wave 2"]) {
      assert.ok(svg.includes(">" + label + "<"), "legend keeps " + label);
    }
    assert.ok(svg.includes('data-hc-handle="true"'), "the slide handle rides the sum plot");
    sumRanges[phase] = yRange(paths[1]); // paths[1] is the sum (second plot)
    // The legacy renderer draws the same three curves.
    const legacy = rt.renderBeatSvg(b1, view, {}).svg;
    assert.equal((legacy.match(/stroke-width="2" fill="none"/g) || []).length, 3, "legacy draws all three curves");
  }
  // The sum genuinely flattens: 2 > √2 > 0 in pixels, ratio ≈ 2/√2.
  assert.ok(sumRanges[0] > sumRanges[0.25], "sum amplitude falls from 2 to √2");
  assert.ok(sumRanges[0.25] > 10 * (sumRanges[0.5] + 0.01), "sum amplitude falls from √2 to ~0");
  assert.ok(sumRanges[0.5] < 2, "the sum line is flat at a half turn");
  assert.ok(Math.abs(sumRanges[0] / sumRanges[0.25] - Math.SQRT2) < 0.2, "pixel ratio ≈ 2/√2");
  // The transfer question: wave 2 at half amplitude, opposed → 0.5 survives.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x2", param: "amp2", value: 0.5 });
  const view = rt.computeView(ls);
  assert.deepEqual(view.readouts.x2.map((r) => r.value), ["0.5"]);
  assert.ok(Math.abs(samplePeak({ amp2: 0.5, phase: 0.5 }) - 0.5) <= 1e-9);
  const svg = rt.renderBeatSvg(b1, view, { editorial: true, cardWidth: 400 }).svg;
  const paths = changeablePaths(svg);
  assert.equal(paths.length, 2, "both input waves still drawn at half amplitude");
  assert.ok(yRange(paths[1]) > 20, "the sum still oscillates at half amplitude");
});

/* ====================== binary search demo (plan section 2) ====================== */

test("binary search: each target moves the midpoint, dims the discarded side, and changes the rendered rows", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "binary_search_demo.json"), "utf8"));
  const lesson = doc.input;
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const b1 = lesson.beats[0];
  const render = () => rt.renderBeatSvg(b1, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  const chipLabels = (svg, cls) =>
    [...svg.matchAll(new RegExp('<g class="hc-seq-chip ' + cls + '"><rect[^>]*/><text[^>]*>([^<]+)</text>', "g"))].map((m) => m[1]);
  // The hot labels are the midpoints in visiting order — the mark moves —
  // and the dim labels are the discarded chips (the midpoint stays hot).
  const expected = {
    14: { hot: ["9", "14"], dim: ["2", "5"], comparisons: "2" },
    2: { hot: ["9", "2"], dim: ["14", "20"], comparisons: "2" },
    9: { hot: ["9"], dim: [], comparisons: "1" },
    20: { hot: ["9", "14", "20"], dim: ["2", "5"], comparisons: "3" },
    5: { hot: ["9", "2", "5"], dim: ["14", "20"], comparisons: "3" },
  };
  for (const target of [14, 2, 9, 20, 5]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "target", value: target });
    const svg = render();
    assert.deepEqual(chipLabels(svg, "is-hot"), expected[target].hot, "midpoint marks at target " + target);
    assert.deepEqual(chipLabels(svg, "is-dim"), expected[target].dim, "discarded shading at target " + target);
    assert.equal(rt.computeView(ls).readouts.x1[0].value, expected[target].comparisons, "comparisons readout");
    // The sub-labels carry the state, not just a number.
    if (target !== 9) assert.ok(svg.includes(">target<"), "target row labelled at " + target);
    if (target !== 9) assert.ok(svg.includes(">mid<"), "midpoint labelled at " + target);
    assert.ok(/mid · found|>found</.test(svg), "found label at " + target);
  }
  // The unsorted contrast: the same rule loses the target — a reader can
  // point at the dimmed 14 and explain why sorting matters.
  const b2 = lesson.beats[1];
  const unsorted = rt.renderBeatSvg(b2, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  assert.deepEqual(chipLabels(unsorted, "is-hot"), ["5"], "midpoint 5 in the unsorted list");
  assert.deepEqual(chipLabels(unsorted, "is-dim"), ["2", "14"], "the discarded side includes the target 14");
  assert.ok(unsorted.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").includes("lost the target"), "the loss is stated");
});

/* ====================== dramatic irony demo (plan section 2) ====================== */

test("dramatic irony: the audience retains the knowledge; the family's mark appears only when the line is public", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "english_dramatic_irony.json"), "utf8"));
  const lesson = doc.input;
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const b4 = lesson.beats.find((b) => b.id === "b4");
  const plain = (svg) => svg.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
  const render = () => plain(rt.renderBeatSvg(b4, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg);
  // The two labeled viewpoints render as ledgers.
  const b3svg = plain(rt.renderBeatSvg(lesson.beats[2], rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg);
  assert.ok(b3svg.includes("YOU, THE AUDIENCE"), "audience viewpoint labelled");
  assert.ok(b3svg.includes("MARCOS AND ELENA"), "character viewpoint labelled");
  // Aside (default): the audience keeps the knowledge; the family does not.
  let svg = render();
  assert.ok(svg.includes("you keep what you know"), "audience retains the information");
  assert.ok(svg.includes("the gap holds"), "aside branch shows");
  assert.ok(svg.includes("Aside: yours alone"), "aside note shows");
  assert.ok(!svg.includes("They hear it too"), "no family knowledge mark while private");
  assert.ok(!svg.includes("Spoken aloud:"), "no spoken-aloud note while private");
  assert.deepEqual(rt.computeView(ls).readouts.x1.map((r) => r.value), ["0", "1"], "family lacks it; irony gap open");
  // Spoken aloud: the family's knowledge mark appears; the audience retains.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "mode", value: 1 });
  svg = render();
  assert.ok(svg.includes("They hear it too"), "family knowledge mark when public");
  assert.ok(svg.includes("Spoken aloud:"), "spoken-aloud note when public");
  assert.ok(svg.includes("you keep what you know"), "audience retains in both states");
  assert.ok(!svg.includes("the gap holds"), "aside branch retired");
  assert.deepEqual(rt.computeView(ls).readouts.x1.map((r) => r.value), ["1", "0"], "family knows; gap closed");
  // Back to the aside: the public mark retires again.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "mode", value: 0 });
  svg = render();
  assert.ok(!svg.includes("They hear it too"), "public mark retires with the control");
  assert.ok(svg.includes("the gap holds"), "aside branch returns");
});

/* ====================== integration follow-up: return to start ====================== */

test("step interactions open on step 0: returning to step 0 restores the opening drawing exactly", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "algebra_balance_scale.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const beat = ls.lesson.beats.find((b) => b.interaction);
  assert.equal(beat.interaction.kind, "step");
  // Step 0 highlights e1 (b1) and n1/n2 (b2); the step beat reveals e2..e4.
  const render = () => ls.lesson.beats.map((b) => rt.renderBeatSvg(b, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg).join("\n");
  // The opening applies step 0 (its highlights/reveals), exactly like returning to 0.
  assert.deepEqual(ls.interactions[beat.interaction.id], { kind: "step", index: 0 });
  const opening = render();
  const openingView = rt.computeView(ls);
  assert.ok(openingView.highlighted.e1 && openingView.highlighted.n1 && openingView.highlighted.n2, "step 0 highlights at the opening");
  assert.ok(opening.includes("hc-el hc-el-hot"), "the opening marks step 0's highlights");
  assert.equal(openingView.visible.e2, undefined, "later step equations stay hidden at the opening");
  // Walk forward to the last step, then back to step 0.
  rt.reduceLessonEvent(state, { type: "step", lessonId: "l1", interactionId: beat.interaction.id, index: beat.interaction.steps.length - 1 });
  assert.notEqual(render(), opening, "a later step draws a different state");
  rt.reduceLessonEvent(state, { type: "step", lessonId: "l1", interactionId: beat.interaction.id, index: 0 });
  assert.equal(render(), opening, "returning to step 0 reproduces the opening drawing");
  assert.deepEqual(rt.computeView(ls).highlighted, openingView.highlighted, "no highlight residue after return");
});

test("value interactions restore the opening on return (english dramatic irony)", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "english_dramatic_irony.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const beat = ls.lesson.beats.find((b) => b.interaction);
  const render = () => rt.renderBeatSvg(beat, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  const opening = render();
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "mode", value: 1 });
  assert.notEqual(render(), opening);
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "mode", value: 0 });
  assert.equal(render(), opening, "returning to the opening value restores the drawing");
});

test("lite-05: a select choice never leaks its highlight onto another focused step; return to start matches the opening", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(root, "fixtures", "canvas", "lesson", "review", "lite-05.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const b1 = ls.lesson.beats.find((b) => b.id === "b1");
  const b4 = ls.lesson.beats.find((b) => b.id === "b4");
  assert.equal(b4.interaction.kind, "select");
  // The opening is option 0 ("aside"): its highlight (the audience node n2)
  // is applied, so returning to option 0 later reproduces this state.
  assert.deepEqual(ls.interactions[b4.interaction.id], { kind: "select", index: 0 });
  assert.equal(rt.computeView(ls).highlighted.n2, true, "opening highlights the aside's audience node");
  const stacked = () => rt.renderBeatSvg(b1, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  const focused = () => rt.renderBeatSvg(b1, rt.computeView(ls), { editorial: true, focused: true, cardWidth: 400 }).svg;
  const openingStacked = stacked();
  const openingFocused = focused();
  assert.ok(openingStacked.includes("hc-el hc-el-hot"), "stacked view shows the aside highlight");
  // Focused step view (ink placement): b1 has no control of its own, so
  // another beat's choice never paints it.
  assert.ok(!openingFocused.includes("hc-el hc-el-hot"), "focused step 0 shows no foreign highlight");
  // Choose "Aloud" in the Try step (b4): n3 is highlighted lesson-wide.
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: b4.interaction.id, index: 1 });
  const view = rt.computeView(ls);
  assert.equal(view.highlighted.n3, true);
  assert.equal(view.highlighted.n2, undefined);
  // The focused b1 drawing is unchanged — no n3 highlight leaks onto step 0.
  assert.equal(focused(), openingFocused, "returning to step 0 in the focused view matches the opening");
  // The stacked view shows the new highlight; returning to option 0 restores
  // the opening drawing exactly.
  assert.ok(stacked().includes("hc-el hc-el-hot"));
  assert.notEqual(stacked(), openingStacked);
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: b4.interaction.id, index: 0 });
  assert.equal(stacked(), openingStacked, "stacked return to option 0 restores the opening");
  assert.equal(focused(), openingFocused);
});

/* ====================== integration follow-up: plot label bounds ====================== */

test("legacy plot guide and point labels stay inside the SVG on a 320px card", () => {
  const lesson = editorialLesson({
    elements: [{
      t: "plot", id: "p1",
      x: { min: 0, max: 6, label: "mol H2" }, y: { min: 0, max: 6, label: "mol" },
      curves: [{ expr: "x / 2", label: "O2 needed" }, { expr: "x", label: "H2O made" }],
      vlines: [{ at: "h2", label: "H2" }],
      hlines: [{ at: "5", label: "a long horizontal guide label" }],
      points: [{ x: "h2", y: "h2 / 2", label: "O2 needed" }],
    }],
    interaction: {
      kind: "drag", id: "d1", prompt: "Drag.", param: "h2",
      min: 0, max: 6, step: 0.5, start: 6,
      readouts: [{ label: "O2 needed", expr: "h2 / 2" }],
    },
  });
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(lesson, 1, "complete", true), OPTS).accepted, true);
  const ls = state.lessons.l1;
  const beat = lesson.beats[1];
  // The same measure renderBeatSvg uses by default (upright, 10px).
  const measure10 = (t) => Math.ceil(String(t).length * 10 * 0.545);
  for (const h2 of [0, 3, 6]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "h2", value: h2 });
    const out = rt.renderBeatSvg(beat, rt.computeView(ls), { cardWidth: 320 });
    assert.ok(!out.svg.includes("<script"));
    const labels = [...out.svg.matchAll(/<text x="([-\d.]+)" y="[-\d.]+"( text-anchor="end")?[^>]*font-size="10"[^>]*>([^<]+)<\/text>/g)];
    assert.ok(labels.length >= 3, "guide and point labels present at h2=" + h2);
    for (const m of labels) {
      const x = Number(m[1]), text = m[3], w = measure10(text);
      const left = m[2] ? x - w : x;
      const right = left + w;
      assert.ok(left >= 0, `label ${JSON.stringify(text)} starts inside at h2=${h2} (left=${left})`);
      assert.ok(right <= out.width, `label ${JSON.stringify(text)} ends inside at h2=${h2} (right=${right} > ${out.width})`);
    }
  }
  // The right-edge point label flips to the left of its point instead of clipping.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "h2", value: 6 });
  const edge = rt.renderBeatSvg(beat, rt.computeView(ls), { cardWidth: 320 }).svg;
  const pointLabel = edge.match(/<text x="([-\d.]+)" y="[-\d.]+" text-anchor="end"[^>]*>O2 needed<\/text>/);
  assert.ok(pointLabel, "edge point label right-aligns (end anchor)");
  assert.ok(Number(pointLabel[1]) <= 296, "end-anchored point label sits inside the board");
});

/* ====================== integration follow-up: composed focused height ====================== */

test("editorial composed focused beat is taller than the bare beat and its measured card height covers every mark", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "cs_grouped_query_attention.json"), "utf8"));
  const state = rt.createLessonState();
  assert.equal(rt.applyLessonUpdate(state, envelope(doc.input, 1, "complete", true), { sourceIds: doc.source_ids, verifiedCrop: true }).accepted, true);
  const ls = state.lessons.l1;
  const view = rt.computeView(ls);
  const b2 = ls.lesson.beats.find((b) => b.id === "b2");
  const bare = rt.renderBeatSvg(b2, view, { editorial: true, cardWidth: 448 });
  const composed = rt.composeFocusedBeat(ls, "b2", view);
  assert.ok(composed, "b2 composes with the KV row and wires from later beats");
  const out = rt.renderBeatSvg(composed, view, { editorial: true, cardWidth: 448 });
  assert.ok(out.height > bare.height, "composed focused beat grows past the bare beat");
  // Measure the composed beat as the focused card: the measured card height
  // covers the rendered SVG (marks inside the card, nothing below it).
  const focusedLesson = Object.assign({}, ls.lesson, { beats: [Object.assign({}, composed, { interaction: b2.interaction })] });
  const sizes = rt.measureLesson(focusedLesson, view, { editorial: true, cardWidth: 448 });
  assert.ok(sizes.height >= out.height, `measured ${sizes.height} covers composed marks ${out.height}`);
  for (const m of out.svg.matchAll(/\bcy="([-\d.]+)"/g)) {
    assert.ok(Number(m[1]) <= out.height, "mark inside the composed SVG height");
  }
});

test("inkHeightCap: the card grows to the tallest free-region zone but never past its content", () => {
  const surface = {
    anchor: { x: 0, y: 0, w: 10, h: 10 },
    zones: [
      { x: 0, y: 435, w: 480, h: 382, tone: "dark" },
      { x: 0, y: 0, w: 200, h: 900, tone: "light" },
      { x: 0, y: 0, w: 480, h: 300, tone: "unknown" },
    ],
  };
  assert.equal(rt.inkHeightCap(surface, 448, 654), 374, "fills the tallest verified zone");
  assert.equal(rt.inkHeightCap(surface, 448, 200), 200, "never exceeds the composed content");
  assert.equal(rt.inkHeightCap(surface, 400, 654), 374, "narrower board still fits the zone");
  assert.equal(rt.inkHeightCap(surface, 480, 654), 0, "no zone wide enough (needs width + 8)");
  assert.equal(rt.inkHeightCap(null, 448, 654), 0, "no surface");
});
