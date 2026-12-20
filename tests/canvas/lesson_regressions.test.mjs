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
const reviewDir = path.join(root, "fixtures", "canvas", "lesson", "review");

function loadFixture(dir, name) {
  const doc = JSON.parse(fs.readFileSync(path.join(dir, name), "utf8"));
  return doc;
}

function mount(doc) {
  const state = rt.createLessonState();
  const res = rt.applyLessonUpdate(
    state,
    { v: 2, request_id: "r1", lesson_id: "l1", rev: 1, phase: "complete", final: true, lesson: doc.input },
    { sourceIds: doc.source_ids, verifiedCrop: true }
  );
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []).slice(0, 240));
  return { state, ls: state.lessons.l1 };
}

function plain(svg) {
  return svg.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim();
}

// Sequence chips in paint order: { label, hot, dim }.
function chips(svg) {
  const out = [];
  for (const m of svg.matchAll(/<g class="hc-seq-chip([^"]*)">([\s\S]*?)<\/g>/g)) {
    const cls = m[1];
    const label = (m[2].match(/<text[^>]*>([^<]*)<\/text>/) || [])[1];
    out.push({ label, hot: /\bis-hot\b/.test(cls), dim: /\bis-dim\b/.test(cls) });
  }
  return out;
}

/* ====================== shared fixtures validate ====================== */

test("regression fixtures validate through the shared contract", () => {
  const cases = [
    [flagshipDir, "econ_price_ceiling.json"],
    [flagshipDir, "chemistry_hydrogen_bond.json"],
    [flagshipDir, "cs_grouped_query_attention_compact.json"],
    [reviewDir, "comp-07.json"],
    [reviewDir, "math-10.json"],
    [reviewDir, "lite-05.json"],
  ];
  for (const [dir, name] of cases) {
    const doc = loadFixture(dir, name);
    const res = contract.validateLesson(doc.input, doc.source_ids, true);
    assert.equal(res.ok, true, name + ": " + JSON.stringify(res.errors || []).slice(0, 240));
  }
});

/* ====================== binary search (comp-07) ====================== */

test("binary search: selecting the unsorted array changes the row, marks 9 midpoint and shades the discarded side incl. 14", () => {
  const doc = loadFixture(reviewDir, "comp-07.json");
  const { state, ls } = mount(doc);
  const beat = ls.lesson.beats.find((b) => b.id === "b5");
  assert.ok(beat && beat.interaction && beat.interaction.kind === "value", "b5 owns the choice control");
  assert.equal(beat.interaction.param, "pick");
  assert.deepEqual(
    beat.interaction.options.map((o) => o.label),
    ["2, 5, 9, 14, 20", "14, 2, 9, 20, 5"]
  );

  const render = () => rt.renderBeatSvg(beat, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;

  // Opening shows the sorted array (option 0) before any input.
  assert.equal(ls.params.pick, 0, "the control opens on the sorted array");
  assert.deepEqual(chips(render()).map((c) => c.label), ["2", "5", "9", "14", "20"], "a row is visible before input");

  // Select the unsorted array: "14, 2, 9, 20, 5".
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "pick", value: 1 });
  const unsorted = render();
  const unsortedChips = chips(unsorted);
  assert.deepEqual(unsortedChips.map((c) => c.label), ["14", "2", "9", "20", "5"], "the actual row is 14, 2, 9, 20, 5");
  assert.equal(unsortedChips[2].hot, true, "9 (midpoint) is emphasized");
  assert.equal(unsortedChips[0].dim, true, "14 on the discarded left side is shaded");
  assert.equal(unsortedChips[1].dim, true, "2 on the discarded left side is shaded");
  assert.equal(unsortedChips[3].dim, false, "20 is kept, not shaded");
  assert.equal(unsortedChips[4].dim, false, "5 is kept, not shaded");
  assert.match(unsorted, />middle<\/text>/, "9 carries the midpoint label");
  const unsortedText = plain(unsorted);
  assert.ok(unsortedText.includes("the search guarantee breaks"), "explains why the guarantee fails");
  assert.ok(unsortedText.includes("loses the target 14"), "names the discarded target");
  assert.ok(unsortedText.includes("discarding the left side (14, 2)"), "shades the discarded left side");
  assert.ok(!unsortedText.includes("cannot hold the target"), "the sorted explanation is not drawn");

  // Select the sorted array: the row changes to 2, 5, 9, 14, 20.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "pick", value: 0 });
  const sorted = render();
  const sortedChips = chips(sorted);
  assert.deepEqual(sortedChips.map((c) => c.label), ["2", "5", "9", "14", "20"], "the row changes with the selection");
  assert.equal(sortedChips[2].hot, true, "9 is still the midpoint");
  assert.equal(sortedChips[0].dim, true, "2 is safely discarded");
  assert.equal(sortedChips[1].dim, true, "5 is safely discarded");
  assert.equal(sortedChips[3].dim, false, "14 is kept in the sorted array");
  assert.match(sorted, />middle<\/text>/);
  const sortedText = plain(sorted);
  assert.ok(sortedText.includes("discarding it is safe"), "sorted case explains why discarding is safe");
  assert.ok(!sortedText.includes("the search guarantee breaks"));

  // Return to the unsorted choice: back to the same row and explanation.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "pick", value: 1 });
  assert.deepEqual(chips(render()).map((c) => c.label), ["14", "2", "9", "20", "5"], "return to start restores the row");
});

/* ====================== price ceiling ====================== */

test("price ceiling: cap P drives price min(P, 80) and demand/supply readouts together", () => {
  const doc = loadFixture(flagshipDir, "econ_price_ceiling.json");
  const { state, ls } = mount(doc);
  const plotBeat = ls.lesson.beats.find((b) => (b.elements || []).some((e) => e.t === "plot"));
  const drag = ls.lesson.beats.map((b) => b.interaction).find(Boolean);
  assert.equal(drag.kind, "drag");
  assert.equal(drag.param, "P");
  assert.equal(drag.min, 0);
  assert.equal(drag.max, 160);
  assert.equal(drag.readouts.length, 3);

  const expected = {
    0: { qd: "70", qs: "0", shortage: "70" },
    60: { qd: "40", qs: "20", shortage: "20" },
    80: { qd: "30", qs: "30", shortage: "0" },
    160: { qd: "30", qs: "30", shortage: "0" },
  };
  const guideXs = {};
  const guideYs = {};
  for (const P of [0, 60, 80, 160]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: drag.id, param: "P", value: P });
    const view = rt.computeView(ls);
    const rows = view.readouts[drag.id];
    assert.deepEqual(rows.map((r) => r.label), ["quantity demanded", "quantity supplied", "shortage"]);
    assert.deepEqual(rows.map((r) => r.value), [expected[P].qd, expected[P].qs, expected[P].shortage], "readouts at cap " + P);

    // The focused drawing carries the plot and its guides.
    const composed = rt.composeFocusedBeat(ls, drag && ls.lesson.beats.find((b) => b.interaction === drag).id, view);
    const svg = rt.renderBeatSvg(composed, view, { editorial: true, cardWidth: 400 }).svg;
    const vx = [...svg.matchAll(/data-guide="v" d="M([-\d.]+)/g)].map((m) => Number(m[1]));
    const hy = [...svg.matchAll(/data-guide="h" d="M[-\d.]+ ([-\d.]+)/g)].map((m) => Number(m[1]));
    assert.equal(vx.length, 2, "Qd and Qs guides at cap " + P);
    assert.equal(hy.length, 2, "cap guide and price-paid guide at cap " + P);
    guideXs[P] = vx;
    guideYs[P] = hy;
    // Cap and transaction price are labeled distinctly.
    const text = plain(svg);
    assert.ok(text.includes("legal cap P"), "cap guide is labeled as the legal cap at " + P);
    assert.ok(text.includes("price paid"), "transaction price guide is labeled at " + P);
    // The x domain fits demand at a zero price (Qd = 70).
    assert.ok(vx.some((x) => x > 0), "both guides sit inside the x domain at cap " + P);
  }
  // Guides move with the cap: Qd/Qs guides differ between binding cap 60 and equilibrium.
  assert.notDeepEqual(guideXs[60], guideXs[80], "quantity guides move when the cap changes");
  assert.notDeepEqual(guideXs[60], guideXs[160], "quantity guides are not at the cap value");
  // When the cap binds (P <= 80) the price-paid line sits on the cap; above $80
  // it stays at equilibrium $80 while the legal cap line rises to P.
  assert.equal(guideYs[60][0], guideYs[60][1], "at a binding cap the price paid equals the cap");
  assert.notEqual(guideYs[160][0], guideYs[160][1], "above equilibrium the price paid stays at $80, distinct from the cap");
  assert.equal(guideYs[160][0], guideYs[80][0], "the price-paid line stays at the equilibrium price");
  assert.equal(guideYs[80][0], guideYs[80][1], "at $80 the cap meets the price");
});

test("price ceiling: the binding note follows the cap across equilibrium", () => {
  const doc = loadFixture(flagshipDir, "econ_price_ceiling.json");
  const { state, ls } = mount(doc);
  const beat = ls.lesson.beats.find((b) => (b.elements || []).some((e) => e.t === "note" && e.when && !e.id));
  assert.ok(beat, "fixture carries id-less conditional notes");
  const render = (P) => {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "P", value: P });
    return rt.renderBeatSvg(beat, rt.computeView(ls), {}).svg;
  };
  const low = plain(render(60));
  const high = plain(render(160));
  assert.ok(low.includes("Ceiling binds") && !low.includes("Not binding"), "binding note at cap 60");
  assert.ok(high.includes("Not binding") && !high.includes("Ceiling binds"), "not-binding note at cap 160");
});

/* ====================== dice (math-10) ====================== */

test("dice: 4, 6 or 10 outcomes are shown with exactly one highlighted and a matching probability", () => {
  const doc = loadFixture(reviewDir, "math-10.json");
  const { state, ls } = mount(doc);
  const beat = ls.lesson.beats.find((b) => b.id === "b4");
  assert.ok(beat && beat.interaction && beat.interaction.kind === "value");
  assert.deepEqual(beat.interaction.options.map((o) => o.value), [6, 4, 10]);

  const cases = [
    { faces: 4, prob: "0.25", frac: "1/4" },
    { faces: 6, prob: "0.1667", frac: "1/6" },
    { faces: 10, prob: "0.1", frac: "1/10" },
  ];
  for (const { faces, prob, frac } of cases) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "x1", param: "faces", value: faces });
    const view = rt.computeView(ls);
    const svg = rt.renderBeatSvg(beat, view, { editorial: true, cardWidth: 400 }).svg;
    const row = chips(svg);
    assert.deepEqual(row.map((c) => c.label), Array.from({ length: faces }, (_, i) => String(i + 1)), "outcomes at " + faces + " faces");
    assert.equal(row.filter((c) => c.hot).length, 1, "exactly one outcome highlighted at " + faces + " faces");
    assert.equal(row[0].hot, true, "the first face is the highlighted outcome");
    const rows = view.readouts.x1;
    assert.equal(rows[0].label, "chance of one face");
    assert.equal(rows[0].value, prob, "probability readout matches " + faces + " faces");
    const text = plain(svg);
    assert.ok(text.includes(frac), "the matching fraction " + frac + " is shown");
    assert.ok(text.includes(faces + " faces → " + frac), "the matching face count is shown");
    for (const other of cases) {
      if (other.faces === faces) continue;
      assert.ok(!text.includes(other.faces + " faces →"), "stale option " + other.faces + " is not shown at " + faces);
    }
  }
});

/* ====================== attention (compact partition) ====================== */

test("attention: 1, 2 and 8 KV heads keep eight query wires and cache fractions 1/8, 1/4 and 1", () => {
  const doc = loadFixture(flagshipDir, "cs_grouped_query_attention_compact.json");
  const { state, ls } = mount(doc);
  const beat = ls.lesson.beats[0];
  assert.equal(beat.interaction.kind, "value");
  assert.equal(beat.interaction.param, "kv");
  const cases = {
    1: { fraction: "0.125", wires: 8, groups: 1 },
    2: { fraction: "0.25", wires: 8, groups: 2 },
    8: { fraction: "1", wires: 8, groups: 8 },
  };
  for (const kv of [1, 2, 8]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: beat.interaction.id, param: "kv", value: kv });
    const view = rt.computeView(ls);
    const svg = rt.renderBeatSvg(beat, view, { editorial: true, cardWidth: 400 }).svg;
    assert.equal((svg.match(/class="hc-wire"/g) || []).length, cases[kv].wires, "eight attached query wires at kv=" + kv);
    assert.equal((svg.match(/data-node="a:g/g) || []).length, cases[kv].groups, "one group per KV head at kv=" + kv);
    assert.equal((svg.match(/font-weight="550"[^>]*>Q\d</g) || []).length, 8, "eight query heads stay visible at kv=" + kv);
    const rows = view.readouts[beat.interaction.id];
    assert.equal(rows[1].label, "cache size vs full MHA");
    assert.equal(rows[1].value, cases[kv].fraction, "cache fraction at kv=" + kv);
  }
});

/* ====================== dramatic irony (lite-05) ====================== */

test("dramatic irony: the Try step shows the question before choosing, then aside vs aloud states", () => {
  const doc = loadFixture(reviewDir, "lite-05.json");
  const { state, ls } = mount(doc);
  const beat = ls.lesson.beats.find((b) => b.id === "b4");
  assert.ok(beat && beat.interaction && beat.interaction.kind === "select");
  const options = beat.interaction.options;
  assert.equal(options.length, 2);
  // The question is not gated behind a choice: it is visible before any input.
  assert.ok(!options.some((o) => (o.reveal || []).includes("w4")), "w4 must not be a reveal target");

  const render = () => rt.renderBeatSvg(beat, rt.computeView(ls), { editorial: true, cardWidth: 400 }).svg;
  const opening = render();
  assert.ok(opening.length > 400, "the Try step opens with a non-empty drawing");
  assert.ok(plain(opening).includes("What if the line were spoken aloud?"), "the question is visible before choosing");
  assert.equal(chips(opening).length, 0, "no sequence marks here");
  // A select opens on option 0 (the aside), so the opening is already a
  // complete example and returning to the start restores the same drawing.
  let view = rt.computeView(ls);
  assert.equal(view.visible.w4, true);
  assert.equal(view.visible.w1, true, "option 0 (aside) opens revealed");
  assert.equal(view.visible.w2, true, "option 0 (aside) opens revealed");
  assert.equal(view.visible.w5, undefined, "aloud outcome hidden before choosing");
  assert.equal(view.highlighted.n2, true, "option 0 highlights the audience");

  // Aside: the audience knows, the characters on stage stay fooled.
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 0 });
  view = rt.computeView(ls);
  assert.equal(view.visible.w1, true, "aside reveals the audience state");
  assert.equal(view.visible.w2, true, "aside reveals the on-stage state");
  assert.equal(view.visible.w5, undefined, "the aloud text stays hidden");
  assert.equal(view.visible.w4, true, "the question stays visible");
  assert.equal(view.highlighted.n2, true, "the audience is highlighted");
  const asideFocused = rt.composeFocusedBeat(ls, "b4", view);
  assert.ok(asideFocused, "the focused Try drawing composes for the aside");
  const asideText = plain(rt.renderBeatSvg(asideFocused, view, { editorial: true, cardWidth: 400 }).svg);
  assert.ok(asideText.includes("audience: knows the plan"), "aside: audience knows");
  assert.ok(asideText.includes("on stage: still fooled"), "aside: on stage fooled");

  // Aloud: the others on stage hear it too — the gap closes.
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 1 });
  view = rt.computeView(ls);
  assert.equal(view.visible.w5, true, "aloud reveals the public state");
  assert.equal(view.visible.w1, undefined, "the aside outcome is retired");
  assert.equal(view.visible.w2, undefined);
  assert.equal(view.visible.w4, true, "the question is still visible");
  assert.equal(view.highlighted.n3, true, "the other characters are highlighted");
  const aloudText = plain(render());
  assert.ok(aloudText.includes("spoken aloud: the others on stage hear it too"), "aloud: public state text");
  assert.ok(aloudText.includes("the gap closes"), "aloud: the knowledge gap closes");
  assert.ok(!aloudText.includes("still fooled"), "no stale aside text");

  // Back to aside: the aside state returns.
  rt.reduceLessonEvent(state, { type: "select", lessonId: "l1", interactionId: "x1", index: 0 });
  view = rt.computeView(ls);
  assert.equal(view.visible.w1, true);
  assert.equal(view.visible.w5, undefined);
});

/* ====================== hydrogen bond ====================== */

test("hydrogen bond: both molecules stay visible across rotation and bond and message agree at the extremes", () => {
  const doc = loadFixture(flagshipDir, "chemistry_hydrogen_bond.json");
  const { state, ls } = mount(doc);
  const dragBeat = ls.lesson.beats.find((b) => b.interaction);
  const drag = dragBeat.interaction;
  assert.equal(drag.param, "angle");
  const mol1Beat = ls.lesson.beats.find((b) => (b.elements || []).some((e) => e.id === "mol1"));
  const mol2Beat = ls.lesson.beats.find((b) => (b.elements || []).some((e) => e.id === "mol2"));
  const hbondBeat = ls.lesson.beats.find((b) => (b.elements || []).some((e) => e.id === "hbond"));
  const messageBeat = ls.lesson.beats.find((b) => (b.elements || []).some((e) => e.t === "note" && e.when && /alignment|hydrogen bond here/i.test(e.text || "")));
  assert.ok(mol1Beat && mol2Beat && hbondBeat && messageBeat);
  const mol1D = mol1Beat.elements.find((e) => e.id === "mol1").d;
  const mol2D = mol2Beat.elements.find((e) => e.id === "mol2").d;

  for (const angle of [0, 45, 90, 140, 180, 220, 270, 360]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: drag.id, param: "angle", value: angle });
    const view = rt.computeView(ls);
    // Both molecules are drawn at every angle.
    assert.ok(rt.renderBeatSvg(mol1Beat, view, {}).svg.includes(mol1D), "first molecule visible at " + angle);
    assert.ok(rt.renderBeatSvg(mol2Beat, view, {}).svg.includes(mol2D), "second molecule visible at " + angle);
    assert.equal(view.visible.mol1, true, "mol1 visible in view at " + angle);
    assert.equal(view.visible.mol2, true, "mol2 visible in view at " + angle);
    const aligned = angle >= 140 && angle <= 220;
    assert.equal(Boolean(view.visible.hbond), aligned, "hydrogen bond shown iff aligned at " + angle);
    assert.equal(view.readouts.x1[0].value, aligned ? "1" : "0", "aligned readout at " + angle);
    const text = plain(rt.renderBeatSvg(messageBeat, view, {}).svg);
    if (aligned) {
      assert.ok(text.includes("Favorable alignment") && !text.includes("No hydrogen bond"), "favorable message at " + angle);
    } else {
      assert.ok(text.includes("No hydrogen bond") && !text.includes("Favorable alignment"), "no-bond message at " + angle);
    }
    // The focused practice drawing keeps the bond and the message in agreement.
    const composed = rt.composeFocusedBeat(ls, dragBeat.id, view);
    assert.ok(composed, "focused drawing at " + angle);
    const focused = rt.renderBeatSvg(composed, view, { editorial: true, cardWidth: 400 }).svg;
    assert.equal(/M 128 96 L 282 72/.test(focused), aligned, "focused bond at " + angle);
    assert.ok(focused.includes(mol2D), "the rotating molecule is in the practice drawing at " + angle);
    const ftext = plain(focused);
    assert.equal(ftext.includes("Favorable alignment"), aligned, "focused message agrees at " + angle);
  }
});
