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

function load(name) {
  return JSON.parse(fs.readFileSync(path.join(flagshipDir, name), "utf8"));
}

function envelope(lesson) {
  return { v: 2, request_id: "r1", lesson_id: "l1", rev: 1, phase: "complete", final: true, lesson };
}

function mount(doc) {
  const state = rt.createLessonState();
  const res = rt.applyLessonUpdate(state, envelope(doc.input), { sourceIds: doc.source_ids, verifiedCrop: true });
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []).slice(0, 240));
  return { state, ls: state.lessons.l1 };
}

// The shared scene group wraps every visible path of a beat:
//   <g transform="translate(tx ty) [scale(s)]"> ...paths... </g>
function parseScene(svg) {
  const m = svg.match(/<g transform="translate\(([-\d.]+) ([-\d.]+)\)(?: scale\(([\d.]+)\))?">([\s\S]*?)<\/g><\/g><\/g>/);
  if (!m) return null;
  const tx = Number(m[1]), ty = Number(m[2]), s = m[3] ? Number(m[3]) : 1;
  return { tx, ty, s, body: m[4], map: (x, y) => [tx + s * x, ty + s * y] };
}

const MOL1_D = "M 77 64 C 77 56 103 56 103 64 C 103 72 77 72 77 64 Z M 80 74 L 62 96 M 100 74 L 118 94 M 53 100 C 53 96 67 96 67 100 C 67 104 53 104 53 100 Z M 113 98 C 113 94 127 94 127 98 C 127 102 113 102 113 98 Z";
const MOL2_D = "M 287 64 C 287 56 313 56 313 64 C 313 72 287 72 287 64 Z M 290 74 L 272 96 M 310 74 L 328 94 M 263 100 C 263 96 277 96 277 100 C 277 104 263 104 263 100 Z M 323 98 C 323 94 337 94 337 98 C 337 102 323 102 323 98 Z";
const HBOND_D = "M 128 96 L 282 72";

test("hydrogen bond: paths in one beat share one coordinate scene; both molecules stay visible in default and focused views", () => {
  const doc = load("chemistry_hydrogen_bond.json");
  const { state, ls } = mount(doc);
  const b1 = ls.lesson.beats.find((b) => b.id === "b1");
  const b2 = ls.lesson.beats.find((b) => b.id === "b2");
  const dragBeat = ls.lesson.beats.find((b) => b.interaction);
  for (const angle of [0, 140, 180, 220, 360]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: dragBeat.interaction.id, param: "angle", value: angle });
    const view = rt.computeView(ls);
    const aligned = angle >= 140 && angle <= 220;
    // Default (stacked) view: mol1 in b1, mol2 (+ the bond when aligned) in b2.
    const b1svg = rt.renderBeatSvg(b1, view, {}).svg;
    const b2svg = rt.renderBeatSvg(b2, view, {}).svg;
    assert.ok(b1svg.includes(MOL1_D), "mol1 drawn at angle " + angle);
    assert.ok(b2svg.includes(MOL2_D), "mol2 drawn at angle " + angle);
    assert.equal(b2svg.includes(HBOND_D), aligned, "bond drawn iff aligned at " + angle);
    // The bond is attached to mol2 inside the same scene, not a separate row.
    const scene2 = parseScene(b2svg);
    assert.ok(scene2, "b2 paths form one scene at angle " + angle);
    assert.ok(scene2.body.includes(MOL2_D));
    if (aligned) {
      assert.ok(scene2.body.includes(HBOND_D), "the bond shares mol2's scene transform");
      assert.ok(scene2.body.includes('stroke-dasharray="6 4"'), "the dashed bond renders dashed");
    } else {
      assert.ok(!b2svg.includes('stroke-dasharray="6 4"'), "no dashed bond while hidden at " + angle);
    }
    // Focused (Editorial Try-it) view: mol2 + bond from b2 AND the static
    // mol1 companion from b1 — both molecules, one scene.
    const composed = rt.composeFocusedBeat(ls, dragBeat.id, view);
    assert.ok(composed, "focused drawing composed at angle " + angle);
    assert.ok(composed.elements.some((e) => e.id === "mol1"), "static mol1 joins the focused scene at angle " + angle);
    const fsvg = rt.renderBeatSvg(composed, view, { editorial: true, cardWidth: 400 }).svg;
    assert.ok(fsvg.includes(MOL1_D), "focused: mol1 visible at angle " + angle);
    assert.ok(fsvg.includes(MOL2_D), "focused: mol2 visible at angle " + angle);
    const scene = parseScene(fsvg);
    assert.ok(scene, "focused paths form one scene at angle " + angle);
    assert.ok(scene.body.includes(MOL1_D) && scene.body.includes(MOL2_D), "both molecules share one transform");
    assert.equal(scene.body.includes(HBOND_D), aligned, "focused: bond shown iff aligned at " + angle);
    if (aligned) assert.ok(scene.body.includes('stroke-dasharray="6 4"'), "focused: dashed bond at " + angle);
    // Scene layout: mol1 on the left, mol2 on the right, the bond endpoints
    // strictly between their centres — all in transformed coordinates.
    const mol1Center = scene.map(90, 80);          // mol1 bbox 53..127 x 56..104
    const mol2Center = scene.map(300, 84);         // mol2 bbox 263..337 x 56..104
    assert.ok(mol1Center[0] < mol2Center[0], "mol1 sits left of mol2 at angle " + angle);
    if (aligned) {
      const [bx1] = scene.map(128, 96);
      const [bx2] = scene.map(282, 72);
      assert.ok(mol1Center[0] < bx1 && bx1 < bx2 && bx2 < mol2Center[0],
        "bond endpoints lie between the molecules at angle " + angle);
    }
    // The scene stays inside the board width.
    const width = Number(fsvg.match(/viewBox="0 0 ([\d.]+)/)[1]);
    assert.ok(scene.map(53, 0)[0] >= -1 && scene.map(337, 0)[0] <= width + 1, "scene inside the board at angle " + angle);
    // "H2O" stays under mol1 (its own molecule's centre).
    const label = fsvg.match(/<text x="([-\d.]+)" y="([-\d.]+)" text-anchor="middle"[^>]*>H2O<\/text>/);
    assert.ok(label, "H2O label present at angle " + angle);
    assert.ok(Math.abs(Number(label[1]) - mol1Center[0]) <= 1.5, "H2O label sits under mol1 at angle " + angle);
  }
});

test("path style: dashed is validated by both contracts and rejected when unknown", () => {
  const base = load("chemistry_hydrogen_bond.json");
  const lesson = JSON.parse(JSON.stringify(base.input));
  const b2 = lesson.beats.find((b) => b.id === "b2");
  const hbond = b2.elements.find((e) => e.id === "hbond");
  assert.equal(hbond.style, "dashed", "fixture bond declares its dashed style");
  const ok = contract.validateLesson(lesson, base.source_ids, true);
  assert.equal(ok.ok, true, JSON.stringify(ok.errors).slice(0, 240));
  const norm = ok.lesson.beats.find((b) => b.id === "b2").elements.find((e) => e.id === "hbond");
  assert.equal(norm.style, "dashed");
  // An unknown style is rejected by the contract.
  hbond.style = "dotted";
  const bad = contract.validateLesson(lesson, base.source_ids, true);
  assert.equal(bad.ok, false);
  assert.ok(bad.errors.some((e) => e.code === "INVALID_VALUE" && e.path.endsWith(".style")), JSON.stringify(bad.errors));
});

test("single-path beats keep their own row, centred and scaled to the board", () => {
  const doc = load("chemistry_hydrogen_bond.json");
  const { state, ls } = mount(doc);
  const b1 = ls.lesson.beats.find((b) => b.id === "b1");
  const out = rt.renderBeatSvg(b1, rt.computeView(ls), {});
  const scene = parseScene(out.svg);
  assert.ok(scene, "single path still renders through the scene transform");
  // mol1 is 74 wide in a 376 board: scale 1, centred horizontally.
  assert.equal(scene.s, 1);
  const [left] = scene.map(53, 0);
  const [right] = scene.map(127, 0);
  assert.ok(Math.abs(left - (out.width - (right - left)) / 2) < 1, "single path centred");
  assert.ok(out.svg.includes(">H2O<"));
});
