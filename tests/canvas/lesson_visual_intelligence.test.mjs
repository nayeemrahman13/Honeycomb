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
const SAMPLE_PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=";
const OPTS = { sourceIds: ["o1"], verifiedCrop: true };

function envelope(lesson, rev = 1, phase = "complete", final = true, ids = {}) {
  return {
    v: 2,
    request_id: ids.request_id || "r1",
    lesson_id: ids.lesson_id || "l1",
    rev,
    phase,
    final,
    lesson,
  };
}

function mountLesson(lesson, sourceIds = ["o1"]) {
  const state = rt.createLessonState();
  const res = rt.applyLessonUpdate(state, envelope(lesson), { sourceIds, verifiedCrop: true });
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []).slice(0, 300));
  return { state, ls: state.lessons.l1 };
}

/* ====================== 1. Node icons & Living Notebook nodes ====================== */

test("INK_WIDTHS are widened to [520, 460, 400, 340]", () => {
  assert.deepEqual(rt.INK_WIDTHS, [520, 460, 400, 340]);
});

test("ICON_PATHS covers all 60 NODE_ICONS with clean inline SVG markup", () => {
  const expected = [...contract.NODE_ICONS].sort();
  const actual = Object.keys(rt.ICON_PATHS).sort();
  assert.equal(expected.length, 60);
  assert.deepEqual(actual, expected);
  for (const name of expected) {
    const markup = rt.ICON_PATHS[name];
    assert.equal(typeof markup, "string", name);
    assert.ok(markup.length > 20, `${name} icon markup too short`);
    assert.ok(/<(path|circle|rect|ellipse|polygon|line)\b/.test(markup), `${name} must use geometric SVG primitives`);
    assert.ok(markup.includes("currentColor"), `${name} must use currentColor`);
    assert.ok(!/<script|https?:|xlink:href|onload|onclick/i.test(markup), `${name} contains forbidden markup`);
  }
});

test("nodeGlyph retires forced server-rack stacks and supports server/database + all 4 styles", () => {
  const lesson = {
    v: 2,
    subject: "Node styles",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Compare node styles and icons.",
      basis: "background",
      elements: [
        { t: "node", id: "plain", label: "Plain", shape: "box" },
        { t: "node", id: "bio", label: "Cell", shape: "circle", icon: "cell", style: "editorial" },
        { t: "node", id: "gly", label: "Leaf", shape: "pill", icon: "leaf", style: "glyph" },
        { t: "node", id: "bdg", label: "Alert", shape: "pill", icon: "flame", style: "badge" },
        { t: "node", id: "srv", label: "API", shape: "box", icon: "server", style: "card" },
        { t: "node", id: "db", label: "Store", shape: "pill", icon: "database", style: "card" },
        { t: "link", from: "plain", to: "bio", style: "arrow" },
      ],
    }],
  };
  const { ls } = mountLesson(lesson);
  const view = rt.computeView(ls);

  // Non-server/non-database nodes must NOT draw isometric stack fills (#132038 / #101c2f).
  const nonInfraBeat = {
    id: "b1",
    caption: "No server stacks here.",
    elements: lesson.beats[0].elements.slice(0, 4).concat([lesson.beats[0].elements[6]]),
  };
  const nonInfraSvg = rt.renderBeatSvg(nonInfraBeat, view, {}).svg;
  assert.ok(!nonInfraSvg.includes("#132038"), "non-server box must not render isometric server stack");
  assert.ok(!nonInfraSvg.includes("#101c2f"), "non-database pill must not render isometric cylinder stack");
  assert.ok(nonInfraSvg.includes('data-node-icon="cell"'));
  assert.ok(nonInfraSvg.includes('data-node-style="editorial"'));
  assert.ok(nonInfraSvg.includes('data-node-style="glyph"'));
  assert.ok(nonInfraSvg.includes('data-node-style="badge"'));
  assert.ok(nonInfraSvg.includes('data-node="plain"'));
  assert.ok(nonInfraSvg.includes('role="button"'));
  assert.ok(nonInfraSvg.includes('aria-pressed="false"'));
  assert.ok(nonInfraSvg.includes('aria-label="Trace Plain"'));
  assert.ok(nonInfraSvg.includes('class="hc-wire"'));

  // Explicit icon="server" and icon="database" DO draw isometric stacks.
  const srvSvg = rt.renderBeatSvg({ id: "s", caption: "s", elements: [lesson.beats[0].elements[4]] }, view, {}).svg;
  const dbSvg = rt.renderBeatSvg({ id: "d", caption: "d", elements: [lesson.beats[0].elements[5]] }, view, {}).svg;
  assert.ok(srvSvg.includes("#132038"), "explicit server icon draws isometric server stack");
  assert.ok(dbSvg.includes("#101c2f"), "explicit database icon draws isometric database stack");
});

/* ====================== 2. Plot fills, animate, draggable guides ====================== */

test("plot.fills renders bounded translucent polygons with labels in both legacy and editorial modes", () => {
  const lesson = {
    v: 2,
    subject: "Area fills",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Fill between curves and to zero baseline.",
      basis: "illustration",
      elements: [{
        t: "plot",
        id: "p1",
        x: { min: 0, max: 10, label: "x" },
        y: { min: -2, max: 10, label: "y" },
        curves: [
          { expr: "8 - 0.5*x", label: "top" },
          { expr: "2 + 0.2*x", label: "bot" },
        ],
        fills: [
          { between: [0, 1], from: "2", to: "6", tone: 1, label: "gap" },
          { between: [1, null], from: "-5", to: "20", tone: 0, label: "base" },
        ],
      }],
    }],
  };
  const { ls } = mountLesson(lesson);
  const view = rt.computeView(ls);
  for (const editorial of [false, true]) {
    const svg = rt.renderBeatSvg(lesson.beats[0], view, { editorial, cardWidth: 400 }).svg;
    const fillMatches = svg.match(/class="hc-plot-fill"/g) || [];
    assert.equal(fillMatches.length, 2, `editorial=${editorial}`);
    assert.ok(svg.includes(">gap<"), `fill label gap editorial=${editorial}`);
    assert.ok(svg.includes(">base<"), `fill label base editorial=${editorial}`);
    assert.ok(svg.includes("clip-path="), `fill must be clipped editorial=${editorial}`);
    assert.ok(!svg.includes("NaN"), `no NaN editorial=${editorial}`);
  }
});

test("plot.animate shifts curves and fills smoothly across t in [0, 2*pi) and loops seamlessly", () => {
  const lesson = {
    v: 2,
    subject: "Wave animation",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Animated wave.",
      basis: "illustration",
      elements: [{
        t: "plot",
        id: "pw",
        animate: true,
        x: { min: 0, max: 1, label: "x" },
        y: { min: -1.5, max: 1.5, label: "y" },
        curves: [{ expr: "sin(6.283185*x - t)", label: "wave" }],
        fills: [{ between: [0, null], tone: 0 }],
      }],
    }],
  };
  const { ls } = mountLesson(lesson);
  const view = rt.computeView(ls);
  for (const editorial of [false, true]) {
    const s0 = rt.renderBeatSvg(lesson.beats[0], view, { editorial, t: 0 }).svg;
    const sPi = rt.renderBeatSvg(lesson.beats[0], view, { editorial, t: Math.PI }).svg;
    const s2Pi = rt.renderBeatSvg(lesson.beats[0], view, { editorial, t: Math.PI * 2 }).svg;
    assert.ok(s0.includes('data-hc-animate="true"'));
    assert.notEqual(s0, sPi, `t=0 and t=PI must differ editorial=${editorial}`);
    // Curves at t=0 and t=2*pi match closely (6.283185 ≈ 2*pi).
    const pathOf = (s) => (s.match(/class="hc-plot-fill"[^>]*d="([^"]+)"/) || [])[1];
    assert.ok(pathOf(s0) && pathOf(sPi) && pathOf(s2Pi));
    assert.notEqual(pathOf(s0), pathOf(sPi));
    assert.equal(pathOf(s0), pathOf(s2Pi), `seamless 2*pi loop editorial=${editorial}`);
  }
});

test("draggable hline and vline emit interactive grip pills wired to drag interactions", () => {
  const lesson = {
    v: 2,
    subject: "Draggable guides",
    anchor: "o1",
    beats: [
      {
        id: "b1",
        caption: "Drag horizontal cap.",
        basis: "illustration",
        elements: [{
          t: "plot",
          id: "ph",
          x: { min: 0, max: 10 },
          y: { min: 0, max: 120 },
          curves: [{ expr: "100 - 5*x" }],
          hlines: [{ at: "cap", label: "ceiling", draggable: true }],
        }],
        interaction: { kind: "drag", id: "ih", prompt: "Move cap", param: "cap", min: 20, max: 100, step: 5, start: 60, unit: "$" },
      },
      {
        id: "b2",
        caption: "Drag vertical probe.",
        basis: "illustration",
        elements: [{
          t: "plot",
          id: "pv",
          x: { min: 0, max: 10 },
          y: { min: 0, max: 100 },
          curves: [{ expr: "10*x" }],
          vlines: [{ at: "vx", label: "probe", draggable: true }],
        }],
        interaction: { kind: "drag", id: "iv", prompt: "Move probe", param: "vx", min: 1, max: 9, step: 1, start: 4 },
      },
    ],
  };
  const { ls } = mountLesson(lesson);
  const view = rt.computeView(ls);
  for (const editorial of [false, true]) {
    const sh = rt.renderBeatSvg(lesson.beats[0], view, { editorial, cardWidth: 400 }).svg;
    assert.ok(sh.includes('data-hc-handle="true"'), `hline handle editorial=${editorial}`);
    assert.ok(sh.includes('data-hc-axis="y"'), `hline axis y editorial=${editorial}`);
    assert.ok(sh.includes("data-hc-plot-y0="), `hline plot-y0 editorial=${editorial}`);
    assert.ok(sh.includes("data-hc-plot-y1="), `hline plot-y1 editorial=${editorial}`);
    assert.ok(sh.includes(">$60<"), `hline pill shows formatted value editorial=${editorial}`);

    const sv = rt.renderBeatSvg(lesson.beats[1], view, { editorial, cardWidth: 400 }).svg;
    assert.ok(sv.includes('data-hc-handle="true"'), `vline handle editorial=${editorial}`);
    assert.ok(sv.includes('data-hc-axis="x"'), `vline axis x editorial=${editorial}`);
    assert.ok(sv.includes("data-hc-plot-x0="), `vline plot-x0 editorial=${editorial}`);
    assert.ok(sv.includes("data-hc-plot-x1="), `vline plot-x1 editorial=${editorial}`);
  }
});

/* ====================== 3. Illustration renderer ====================== */

test("placeIllustration renders placeholder, inline src, view.assets, aspect ratios, regions, and flows", () => {
  const lesson = {
    v: 2,
    subject: "Leaf cutaway",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Cutaway leaf.",
      basis: "illustration",
      elements: [{
        t: "illustration",
        id: "ill1",
        prompt: "Cutaway botanical leaf diagram.",
        alt: "Cross section of a leaf",
        style: "cutaway",
        aspect: "16:9",
        regions: [
          { id: "r1", label: "Root", x: 0.2, y: 0.8, tone: 1, detail: "Absorbs water." },
          { id: "r2", label: "Leaf", x: 0.8, y: 0.2, tone: 0, detail: "Releases vapor.", when: "open == 1" },
        ],
        flows: [
          { from: "r1", to: "r2", label: "xylem", tone: 2, speed: "1 + open", when: "open == 1" },
        ],
      }],
      interaction: {
        kind: "value",
        id: "i1",
        prompt: "Toggle stomata.",
        param: "open",
        options: [{ value: 0, label: "Closed" }, { value: 1, label: "Open" }],
      },
    }],
  };
  const { state, ls } = mountLesson(lesson);

  // Placeholder when no src & no asset; open=0 hides r2 and flow.
  let view = rt.computeView(ls);
  let out = rt.renderBeatSvg(lesson.beats[0], view, { cardWidth: 400 });
  assert.ok(out.svg.includes('data-ill-placeholder="true"'));
  assert.ok(out.svg.includes("Cross section of a leaf"));
  assert.ok(out.svg.includes('data-region-id="r1"'));
  assert.ok(!out.svg.includes('data-region-id="r2"'));
  assert.ok(!out.svg.includes("hc-ill-flow"));
  assert.ok(out.svg.includes('data-ill-aspect="16:9"'));

  // open=1 reveals r2 and flow with speed-scaled duration.
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "i1", param: "open", value: 1 });
  view = rt.computeView(ls);
  out = rt.renderBeatSvg(lesson.beats[0], view, { cardWidth: 400 });
  assert.ok(out.svg.includes('data-region-id="r2"'));
  assert.ok(out.svg.includes('class="hc-ill-flow"'));
  const durMatch = out.svg.match(/animation-duration:([\d.]+)s/);
  assert.ok(durMatch && Number(durMatch[1]) > 0 && Number(durMatch[1]) < 2.4, "speed=2 shortens flow duration");

  // Asset arrives: renders <image> and drops placeholder without resetting open=1.
  const aRes = rt.applyLessonAsset(state, {
    v: 2, request_id: "r1", lesson_id: "l1", element_id: "ill1",
    data_url: SAMPLE_PNG, width: 512, height: 288, elapsed_ms: 420, cached: false,
  });
  assert.equal(aRes.accepted, true);
  assert.equal(ls.params.open, 1);
  view = rt.computeView(ls);
  out = rt.renderBeatSvg(lesson.beats[0], view, { cardWidth: 400 });
  assert.ok(out.svg.includes('class="hc-ill-img"'));
  assert.ok(out.svg.includes(SAMPLE_PNG));
  assert.ok(!out.svg.includes('data-ill-placeholder="true"'));
  assert.ok(out.svg.includes('data-region-id="r2"'));
});

/* ====================== 4. Particles renderer ====================== */

test("placeParticles clamps counts to 0..32, renders membrane pores, and sets flux direction", () => {
  const lesson = {
    v: 2,
    subject: "Particles",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Particle clamping and flux.",
      basis: "illustration",
      elements: [{
        t: "particles",
        id: "pt1",
        compartments: [
          { id: "c1", label: "Left", tone: 0 },
          { id: "c2", label: "Right", tone: 1 },
        ],
        membrane: { style: "selective", pores: 5, label: "Pores" },
        species: [
          { id: "a", label: "A", radius: 4, tone: 0, crosses: true, counts: ["100", "-4"] },
        ],
        flux: { expr: "dir", label: "net flow" },
      }],
      interaction: {
        kind: "value",
        id: "id1",
        prompt: "Direction",
        param: "dir",
        options: [{ value: 1, label: "Right" }, { value: 0, label: "Balanced" }, { value: -2, label: "Left" }],
      },
    }],
  };
  const { state, ls } = mountLesson(lesson);
  const render = () => rt.renderBeatSvg(lesson.beats[0], rt.computeView(ls), {}).svg;

  let svg = render();
  const c1Count = (svg.match(/data-particle-species="a" data-compartment="c1"/g) || []).length;
  const c2Count = (svg.match(/data-particle-species="a" data-compartment="c2"/g) || []).length;
  assert.equal(c1Count, 32, "100 clamped strictly to 32");
  assert.equal(c2Count, 0, "-4 clamped strictly to 0");
  assert.equal((svg.match(/data-pore="true"/g) || []).length, 5, "exact pore count rendered");
  assert.ok(svg.includes('data-flux-dir="right"'));

  // Deterministic across repeated renders.
  assert.equal(render(), svg);

  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "id1", param: "dir", value: 0 });
  svg = render();
  assert.ok(svg.includes('data-flux-dir="balanced"'));
  assert.ok(svg.includes("⇄"));

  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "id1", param: "dir", value: -2 });
  svg = render();
  assert.ok(svg.includes('data-flux-dir="left"'));
  assert.ok(svg.includes("←"));
});

/* ====================== 5. Stage renderer ====================== */

test("placeStage computes rotated/scaled attach anchors and renders all 15 STAGE_KINDS", () => {
  const lesson = {
    v: 2,
    subject: "Stage geometry",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "All stage primitives and rotated anchor attachment.",
      basis: "illustration",
      elements: [{
        t: "stage",
        id: "st1",
        width: 400,
        height: 240,
        objects: [
          { id: "beam", kind: "bar", x: 200, y: 120, w: 100, h: 10, rotate: 90, scale: 1, tone: 0 },
          { id: "topWt", kind: "weight", attach: "beam.left", w: 20, h: 20, label: "W" },
          { id: "botTri", kind: "triangle", attach: "beam.right", w: 20, h: 20 },
          { id: "c1", kind: "circle", x: 40, y: 40, r: 10 },
          { id: "r1", kind: "rect", x: 80, y: 40, w: 24, h: 14 },
          { id: "sp1", kind: "spring", attach: "c1.right", to: "r1.left" },
          { id: "l1", kind: "lens", x: 120, y: 40, w: 14, h: 40 },
          { id: "p1", kind: "prism", x: 160, y: 40, w: 30, h: 30 },
          { id: "ray1", kind: "ray", x: 90, y: 40, to: "l1.center" },
          { id: "w1", kind: "wave", x: 250, y: 40, w: 60, h: 16 },
          { id: "bk1", kind: "bucket", x: 330, y: 40, w: 28, h: 26 },
          { id: "at1", kind: "atom", x: 40, y: 190, r: 12 },
          { id: "at2", kind: "atom", x: 90, y: 190, r: 12 },
          { id: "bd1", kind: "bond", attach: "at1.right", to: "at2.left", style: "dashed" },
          { id: "ar1", kind: "arrow", x: 280, y: 190, angle: 0, length: 40, label: "F" },
          { id: "lb1", kind: "label", x: 340, y: 190, label: "done" },
        ],
      }],
    }],
  };
  const { ls } = mountLesson(lesson);
  const svg = rt.renderBeatSvg(lesson.beats[0], rt.computeView(ls), {}).svg;

  // All 15 STAGE_KINDS rendered.
  for (const kind of contract.STAGE_KINDS) {
    assert.ok(svg.includes(`data-stage-kind="${kind}"`), `missing stage kind ${kind}`);
  }
  // Rotated beam (x=200, y=120, w=100, rotate=90 deg):
  // beam.left -> (200, 70), beam.right -> (200, 170).
  const wtMatch = svg.match(/data-stage-obj="topWt"[^>]*data-cx="([-\d.]+)" data-cy="([-\d.]+)"/);
  const triMatch = svg.match(/data-stage-obj="botTri"[^>]*data-cx="([-\d.]+)" data-cy="([-\d.]+)"/);
  assert.ok(wtMatch && triMatch);
  assert.ok(Math.abs(Number(wtMatch[1]) - 200) < 0.2 && Math.abs(Number(wtMatch[2]) - 70) < 0.2, `got ${wtMatch.slice(1)}`);
  assert.ok(Math.abs(Number(triMatch[1]) - 200) < 0.2 && Math.abs(Number(triMatch[2]) - 170) < 0.2, `got ${triMatch.slice(1)}`);
  assert.ok(!svg.includes("NaN"));
});

/* ====================== 6. Storyboard renderer ====================== */

test("placeStoryboard supports split, strip, and timeline layouts with when filtering", () => {
  for (const layout of ["split", "strip", "timeline"]) {
    const lesson = {
      v: 2,
      subject: `Storyboard ${layout}`,
      anchor: "o1",
      beats: [{
        id: "b1",
        caption: "Panels.",
        basis: "interpretation",
        elements: [{
          t: "storyboard",
          id: "sb1",
          layout,
          panels: [
            { id: "p1", title: "First", actor: "Alice", date: "1900", icon: "eye", status: "known", speech: "Hello", quote: "Quoted line" },
            { id: "p2", title: "Second", actor: "Bob", date: "1950", icon: "lock", status: "hidden", when: "show == 1" },
          ],
        }],
        interaction: {
          kind: "value", id: "i1", prompt: "Show", param: "show",
          options: [{ value: 0, label: "Hide" }, { value: 1, label: "Show" }],
        },
      }],
    };
    const { state, ls } = mountLesson(lesson);
    let svg = rt.renderBeatSvg(lesson.beats[0], rt.computeView(ls), {}).svg;
    assert.ok(svg.includes(`data-storyboard-layout="${layout}"`));
    assert.ok(svg.includes('data-panel-id="p1"'));
    assert.ok(!svg.includes('data-panel-id="p2"'), `${layout} filters hidden panel`);
    assert.ok(svg.includes("Quoted line"));

    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "i1", param: "show", value: 1 });
    svg = rt.renderBeatSvg(lesson.beats[0], rt.computeView(ls), {}).svg;
    assert.ok(svg.includes('data-panel-id="p2"'));
    if (layout === "strip") assert.ok(svg.includes("hc-sb-chevron"), "strip draws chevron connectors");
    if (layout === "timeline") assert.ok(svg.includes(">1950<"), "timeline shows milestone date");
  }
});

/* ====================== 7. applyLessonAsset validation & state safety ====================== */

test("applyLessonAsset preserves learner state and rejects invalid URLs and mismatched ids", () => {
  const lesson = {
    v: 2,
    subject: "Asset test",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Illustration.",
      basis: "illustration",
      elements: [{ t: "illustration", id: "ill1", prompt: "A crisp volcano cutaway diagram." }],
      interaction: {
        kind: "drag", id: "d1", prompt: "Pressure", param: "p", min: 0, max: 100, step: 10, start: 20,
      },
    }],
  };
  const { state, ls } = mountLesson(lesson);
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "d1", param: "p", value: 70 });

  const base = { v: 2, request_id: "r1", lesson_id: "l1", element_id: "ill1", data_url: SAMPLE_PNG, width: 256, height: 192, elapsed_ms: 100, cached: true };
  assert.equal(rt.applyLessonAsset(state, { ...base, data_url: "https://evil.example/x.png" }).accepted, false);
  assert.equal(rt.applyLessonAsset(state, { ...base, data_url: "data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=" }).accepted, false);
  assert.equal(rt.applyLessonAsset(state, { ...base, lesson_id: "other" }).accepted, false);
  assert.equal(rt.applyLessonAsset(state, { ...base, request_id: "stale-req" }).accepted, false);
  assert.equal(rt.applyLessonAsset(state, base).accepted, true);

  assert.equal(ls.params.p, 70, "learner param preserved after asset");
  assert.equal(rt.computeView(ls).assets.ill1, SAMPLE_PNG);

  // Higher-rev update preserves stored assets too.
  rt.applyLessonUpdate(state, envelope(lesson, 2, "complete", true), OPTS);
  assert.equal(rt.computeView(state.lessons.l1).assets.ill1, SAMPLE_PNG);
});

/* ====================== 8. Focus composition across new element kinds ====================== */

test("composeFocusedBeat tracks dependencies in fills, particles, stage, storyboard, and illustration", () => {
  const cases = [
    ["particles", { t: "particles", id: "e2", compartments: [{ id: "c1", label: "A" }], species: [{ id: "s1", label: "S", radius: 4, counts: ["k"] }] }],
    ["stage", { t: "stage", id: "e2", objects: [{ id: "o1", kind: "circle", x: "100 + k*10", y: 100, r: 10 }] }],
    ["storyboard", { t: "storyboard", id: "e2", panels: [{ id: "p1", title: "A" }, { id: "p2", title: "B", when: "k >= 1" }] }],
    ["illustration", { t: "illustration", id: "e2", prompt: "Diagram of a mountain pass.", regions: [{ id: "r1", label: "Peak", x: 0.5, y: 0.3, when: "k >= 1" }] }],
    ["plot.fills", { t: "plot", id: "e2", x: { min: 0, max: 10 }, y: { min: 0, max: 10 }, curves: [{ expr: "5" }], fills: [{ between: [0, null], from: "0", to: "k" }] }],
  ];
  for (const [name, elem] of cases) {
    const lesson = {
      v: 2,
      subject: `Focus ${name}`,
      anchor: "o1",
      beats: [
        {
          id: "b1", caption: "Control beat.", basis: "source",
          elements: [{ t: "text", id: "t1", text: "Control" }],
          interaction: { kind: "value", id: "i1", prompt: "Set k", param: "k", options: [{ value: 1, label: "1" }, { value: 2, label: "2" }] },
        },
        { id: "b2", caption: "Dependent beat.", basis: "illustration", elements: [elem] },
      ],
    };
    const { ls } = mountLesson(lesson);
    const view = rt.computeView(ls);
    const composed = rt.composeFocusedBeat(ls, "b1", view);
    assert.ok(composed, `${name} should compose into focused beat`);
    assert.ok(composed.elements.some((e) => e.id === "e2"), `${name} element included in focused beat`);
  }
});

/* ====================== 9. All 6 new flagship fixtures ====================== */

const NEW_FLAGSHIPS = [
  "biology_osmosis_particles.json",
  "chemistry_catalysis_energy.json",
  "geology_volcano_cutaway.json",
  "literature_othello_storyboard.json",
  "physics_lever_stage.json",
  "physics_wave_living.json",
];

test("all 6 new flagship fixtures validate and render cleanly in both legacy and editorial modes", () => {
  for (const file of NEW_FLAGSHIPS) {
    const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, file), "utf8"));
    const vres = contract.validateLesson(doc.input, doc.source_ids, true);
    assert.equal(vres.ok, true, `${file} failed contract validation: ${JSON.stringify(vres.errors)}`);
    const { state, ls } = mountLesson(doc.input, doc.source_ids);
    const view = rt.computeView(ls);
    for (const editorial of [false, true]) {
      for (const beat of ls.lesson.beats) {
        const out = rt.renderBeatSvg(beat, view, { editorial, cardWidth: 460 });
        assert.ok(out.svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg"'), `${file}:${beat.id}`);
        assert.ok(!out.svg.includes("<script"), `${file}:${beat.id} script`);
        assert.ok(!out.svg.includes("NaN"), `${file}:${beat.id} NaN`);
        assert.ok(!out.svg.includes("undefined"), `${file}:${beat.id} undefined`);
        assert.ok(out.svg.length > 180, `${file}:${beat.id} empty`);
      }
    }
    // Check composeFocusedBeat runs cleanly for interactive beats too.
    for (const beat of ls.lesson.beats) {
      if (beat.interaction) {
        const comp = rt.composeFocusedBeat(ls, beat.id, rt.computeView(ls));
        if (comp) {
          const out = rt.renderBeatSvg(comp, rt.computeView(ls), { editorial: true, cardWidth: 460 });
          assert.ok(!out.svg.includes("NaN"), `${file}:focused:${beat.id} NaN`);
        }
      }
    }
  }
});

/* ====================== 10. Minimal synthetic DOM tests ====================== */

function makeFakeDom() {
  let nextRaf = 1;
  const rafQueue = new Map();
  const win = {
    addEventListener() {},
    removeEventListener() {},
    requestAnimationFrame(fn) {
      const id = nextRaf++;
      rafQueue.set(id, fn);
      return id;
    },
    cancelAnimationFrame(id) {
      rafQueue.delete(id);
    },
    getComputedStyle() {
      return { fontStyle: "normal", fontWeight: "400", fontFamily: "sans-serif", fontSize: "16px", letterSpacing: "0px" };
    },
  };

  class FakeNode {
    constructor(nodeType, text = "") {
      this.nodeType = nodeType;
      this.parentNode = null;
      this.childNodes = [];
      this.textContent = text;
    }
    get firstChild() { return this.childNodes[0] || null; }
    get nextSibling() {
      if (!this.parentNode) return null;
      const i = this.parentNode.childNodes.indexOf(this);
      return i >= 0 ? (this.parentNode.childNodes[i + 1] || null) : null;
    }
    get isConnected() {
      let cur = this;
      while (cur.parentNode) cur = cur.parentNode;
      return cur === doc.body;
    }
    appendChild(child) {
      if (child.parentNode) child.parentNode.removeChild(child);
      child.parentNode = this;
      this.childNodes.push(child);
      return child;
    }
    insertBefore(child, ref) {
      if (!ref) return this.appendChild(child);
      if (child.parentNode) child.parentNode.removeChild(child);
      const i = this.childNodes.indexOf(ref);
      if (i < 0) return this.appendChild(child);
      child.parentNode = this;
      this.childNodes.splice(i, 0, child);
      return child;
    }
    removeChild(child) {
      const i = this.childNodes.indexOf(child);
      if (i >= 0) {
        this.childNodes.splice(i, 1);
        child.parentNode = null;
      }
      return child;
    }
    remove() { if (this.parentNode) this.parentNode.removeChild(this); }
    replaceChildren(...kids) {
      this.childNodes.forEach((c) => { c.parentNode = null; });
      this.childNodes = [];
      kids.forEach((k) => this.appendChild(k));
    }
    after(node) {
      if (!this.parentNode) return;
      this.parentNode.insertBefore(node, this.nextSibling);
    }
    contains(target) {
      if (target === this) return true;
      return this.childNodes.some((c) => c === target || (c.contains && c.contains(target)));
    }
  }

  function decodeEntities(s) {
    return String(s).replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
  }

  function parseMarkup(html, parent) {
    const tokenRe = /<!--[\s\S]*?-->|<\/([A-Za-z][A-Za-z0-9:-]*)\s*>|<([A-Za-z][A-Za-z0-9:-]*)((?:\s+[^=>\s/]+(?:\s*=\s*(?:"[^"]*"|'[^']*'))?)*)\s*(\/?)>|([^<]+)/g;
    const stack = [parent];
    let m;
    while ((m = tokenRe.exec(html)) !== null) {
      const cur = stack[stack.length - 1];
      if (m[1]) {
        if (stack.length > 1) stack.pop();
      } else if (m[2]) {
        const el = new FakeEl(m[2]);
        const attrStr = m[3] || "";
        const attrRe = /([^\s=>/]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'))?/g;
        let am;
        while ((am = attrRe.exec(attrStr)) !== null) {
          el.setAttribute(am[1], decodeEntities(am[2] !== undefined ? am[2] : (am[3] || "")));
        }
        cur.appendChild(el);
        if (!m[4]) stack.push(el);
      } else if (m[5]) {
        cur.appendChild(new FakeNode(3, decodeEntities(m[5])));
      }
    }
  }

  class FakeEl extends FakeNode {
    constructor(tag) {
      super(1);
      this.tagName = tag.toUpperCase();
      this._attrs = new Map();
      this._listeners = new Map();
      this.style = { cssText: "" };
      this.dataset = {};
      this.hidden = false;
      this.disabled = false;
      this.offsetWidth = 400;
      this.offsetHeight = 200;
      this.offsetTop = 0;
      this.scrollHeight = 200;
      this.clientHeight = 200;
      this.scrollTop = 0;
      const self = this;
      this.classList = {
        _set() { return new Set((self.getAttribute("class") || "").split(/\s+/).filter(Boolean)); },
        add(...cs) { const s = this._set(); cs.forEach((c) => s.add(c)); self.setAttribute("class", [...s].join(" ")); },
        remove(...cs) { const s = this._set(); cs.forEach((c) => s.delete(c)); self.setAttribute("class", [...s].join(" ")); },
        toggle(c, force) {
          const s = this._set();
          const on = force === undefined ? !s.has(c) : !!force;
          if (on) s.add(c); else s.delete(c);
          self.setAttribute("class", [...s].join(" "));
          return on;
        },
        contains(c) { return this._set().has(c); },
      };
    }
    get attributes() {
      return [...this._attrs.entries()].map(([name, value]) => ({ name, value }));
    }
    get firstElementChild() {
      return this.childNodes.find((c) => c.nodeType === 1) || null;
    }
    get children() {
      return this.childNodes.filter((c) => c.nodeType === 1);
    }
    get ownerDocument() { return doc; }
    get ownerSVGElement() {
      let cur = this;
      while (cur) {
        if (cur.tagName === "SVG") return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    get className() { return this.getAttribute("class") || ""; }
    set className(v) { this.setAttribute("class", v); }
    get innerHTML() {
      return this.childNodes.map((c) => c.nodeType === 3 ? c.textContent : c.outerHTML).join("");
    }
    get textContent() {
      return this.childNodes.map((c) => c.textContent || "").join("");
    }
    set textContent(v) {
      this.childNodes.forEach((c) => { c.parentNode = null; });
      this.childNodes = v ? [new FakeNode(3, String(v))] : [];
    }
    set innerHTML(html) {
      this.childNodes.forEach((c) => { c.parentNode = null; });
      this.childNodes = [];
      if (html) parseMarkup(html, this);
    }
    get outerHTML() {
      const attrs = [...this._attrs.entries()].map(([k, v]) => ` ${k}="${v}"`).join("");
      return `<${this.tagName.toLowerCase()}${attrs}>${this.innerHTML}</${this.tagName.toLowerCase()}>`;
    }
    setAttribute(name, value) {
      const v = String(value);
      this._attrs.set(name, v);
      if (name.startsWith("data-")) {
        const camel = name.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        this.dataset[camel] = v;
      }
    }
    getAttribute(name) { return this._attrs.has(name) ? this._attrs.get(name) : null; }
    hasAttribute(name) { return this._attrs.has(name); }
    removeAttribute(name) {
      this._attrs.delete(name);
      if (name.startsWith("data-")) {
        const camel = name.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
        delete this.dataset[camel];
      }
    }
    addEventListener(type, fn) {
      if (!this._listeners.has(type)) this._listeners.set(type, []);
      this._listeners.get(type).push(fn);
    }
    removeEventListener(type, fn) {
      const list = this._listeners.get(type);
      if (!list) return;
      const i = list.indexOf(fn);
      if (i >= 0) list.splice(i, 1);
    }
    dispatchEvent(ev) {
      ev.target = ev.target || this;
      ev.preventDefault = ev.preventDefault || (() => {});
      ev.stopPropagation = ev.stopPropagation || (() => {});
      let cur = this;
      while (cur) {
        const list = cur._listeners ? (cur._listeners.get(ev.type) || []) : [];
        list.slice().forEach((fn) => fn.call(cur, ev));
        cur = cur.parentNode;
      }
    }
    matches(sel) {
      return sel.split(",").some((part) => {
        const s = part.trim();
        if (!s) return false;
        const mTag = /^[A-Za-z][A-Za-z0-9-]*/.exec(s);
        if (mTag && this.tagName !== mTag[0].toUpperCase()) return false;
        for (const cm of s.matchAll(/\.([A-Za-z0-9_-]+)/g)) {
          if (!this.classList.contains(cm[1])) return false;
        }
        for (const am of s.matchAll(/\[([^\]=]+)(?:="([^"]*)")?\]/g)) {
          const val = this.getAttribute(am[1]);
          if (val === null) return false;
          if (am[2] !== undefined && val !== am[2]) return false;
        }
        return true;
      });
    }
    closest(sel) {
      let cur = this;
      while (cur && cur.nodeType === 1) {
        if (cur.matches(sel)) return cur;
        cur = cur.parentNode;
      }
      return null;
    }
    querySelectorAll(sel) {
      const out = [];
      const visit = (n) => {
        for (const c of n.childNodes) {
          if (c.nodeType === 1) {
            if (c.matches(sel)) out.push(c);
            visit(c);
          }
        }
      };
      visit(this);
      return out;
    }
    querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
    scrollTo() {}
    focus() { doc.activeElement = this; }
    getScreenCTM() { return { inverse: () => ({ a: 1, b: 0, c: 0, d: 1, e: 0, f: 0 }) }; }
  }

  const doc = {
    defaultView: win,
    activeElement: null,
    createElement: (tag) => new FakeEl(tag),
    createTextNode: (text) => new FakeNode(3, text),
  };
  doc.body = new FakeEl("body");

  function flushRaf(ts = 16) {
    const entries = [...rafQueue.entries()];
    rafQueue.clear();
    for (const [, fn] of entries) fn(ts);
  }
  return { doc, win, rafQueue, flushRaf, host: doc.body };
}

test("DOM: pedagogy UX (predict, aha toggle, depth_tier filter, terms spotlight) and acceptAsset", () => {
  const dom = makeFakeDom();
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCaf = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = dom.win.requestAnimationFrame;
  globalThis.cancelAnimationFrame = dom.win.cancelAnimationFrame;
  try {
    const canvas = rt.createLessonCanvas(dom.host, {
      getSourceIds: () => ["o1", "o2"],
      isVerifiedCrop: () => true,
      getViewport: () => ({ width: 1200, height: 800 }),
      getObstacles: () => [],
      prefersReducedMotion: () => false,
    });
    const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "biology_osmosis_particles.json"), "utf8"));
    const res = canvas.accept(envelope(doc.input, 1, "complete", true));
    assert.equal(res.accepted, true);
    dom.flushRaf(16);

    const el = canvas.getElement();
    // Depth tier filter defaults to mechanism: b1 (intuition) + b2 (mechanism) visible, b3 (formal) hidden.
    const tierBar = el.querySelector("[data-depth-filter]");
    assert.ok(tierBar, "depth tier filter pill mounted");
    const b1 = el.querySelector('[data-beat-id="b1"]');
    const b3 = el.querySelector('[data-beat-id="b3"]');
    assert.equal(b1.hidden, false);
    assert.equal(b3.hidden, true, "formal beat hidden by default");

    // Predict card renders above controls.
    const kids = b1.childNodes.filter((n) => n.nodeType === 1);
    const predIdx = kids.findIndex((n) => n.classList.contains("hc-predict"));
    const ctrlIdx = kids.findIndex((n) => n.classList.contains("hc-lesson-controls"));
    assert.ok(predIdx >= 0 && ctrlIdx > predIdx, "predict card sits above controls");

    // Terms: "membrane" is in caption -> .hc-term; "osmosis" is not -> .hc-term-chip.
    const inlineTerm = b1.querySelector('.hc-term[data-term-tone="2"]');
    const chipTerm = b1.querySelector('.hc-term-chip[data-term-tone="0"]');
    assert.ok(inlineTerm && /membrane/i.test(inlineTerm.textContent));
    assert.ok(chipTerm && /osmosis/i.test(chipTerm.textContent));
    inlineTerm.dispatchEvent({ type: "pointerenter" });
    assert.equal(b1.getAttribute("data-spotlight-tone"), "2");
    inlineTerm.dispatchEvent({ type: "pointerleave" });
    assert.equal(b1.getAttribute("data-spotlight-tone"), null);

    // aha banner hidden at default solute=8; appears when solute=0.
    assert.equal(b1.querySelector(".hc-aha"), null);
    const range = b1.querySelector(".hc-range");
    range.value = "0";
    range.dispatchEvent({ type: "input" });
    dom.flushRaf(32);
    assert.ok(b1.querySelector('.hc-aha[role="status"]'), "aha banner appears when solute == 0");

    // Switching depth tier to Formal reveals b3 without resetting solute=0.
    const formalBtn = el.querySelector('[data-tier-value="formal"]');
    formalBtn.dispatchEvent({ type: "click" });
    dom.flushRaf(48);
    assert.equal(b3.hidden, false, "formal beat visible after selecting Formal");
    assert.equal(canvas.getState().lessons.l1.params.solute, 0, "user param preserved across depth switch");

    canvas.dispose();
    assert.equal(dom.rafQueue.size, 0, "rAF cancelled on dispose");
  } finally {
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCaf;
  }
});

test("DOM: animated plot toggle, illustration pin detail, acceptAsset, and reduced motion", () => {
  const dom = makeFakeDom();
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCaf = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = dom.win.requestAnimationFrame;
  globalThis.cancelAnimationFrame = dom.win.cancelAnimationFrame;
  try {
    let reduced = false;
    const canvas = rt.createLessonCanvas(dom.host, {
      getSourceIds: () => ["o1"],
      isVerifiedCrop: () => true,
      getViewport: () => ({ width: 1200, height: 800 }),
      getObstacles: () => [],
      prefersReducedMotion: () => reduced,
    });
    const lesson = {
      v: 2,
      subject: "Live & illustrated",
      anchor: "o1",
      beats: [
        {
          id: "b1",
          caption: "Animated wave.",
          basis: "illustration",
          elements: [{
            t: "plot", id: "pw", animate: true,
            x: { min: 0, max: 1 }, y: { min: -1.5, max: 1.5 },
            curves: [{ expr: "sin(6.283185*x - t)" }],
          }],
        },
        {
          id: "b2",
          caption: "Interactive cutaway.",
          basis: "illustration",
          elements: [{
            t: "illustration", id: "ill1", prompt: "Cutaway diagram of a cell.",
            regions: [
              { id: "nuc", label: "Nucleus", x: 0.5, y: 0.5, tone: 0, detail: "Stores DNA." },
              { id: "mem", label: "Membrane", x: 0.8, y: 0.5, tone: 1, detail: "Controls traffic." },
            ],
          }],
        },
      ],
    };
    canvas.accept(envelope(lesson, 1, "complete", true));
    dom.flushRaf(16);

    const el = canvas.getElement();
    const toggle = el.querySelector('[data-hc-anim-toggle="true"]');
    assert.ok(toggle, "Play/Pause button mounted on animated plot beat");
    assert.equal(toggle.getAttribute("aria-pressed"), "true");
    assert.ok(dom.rafQueue.size > 0, "motion rAF active while playing");

    // Advance one animation frame -> wave updates in place without losing toggle.
    const curvePaths = () => el.querySelector("svg").querySelectorAll("path").filter((p) => p.getAttribute("stroke-width") === "2");
    const beforeD = curvePaths()[0].getAttribute("d");
    dom.flushRaf(600);
    dom.flushRaf(1200);
    const afterD = curvePaths()[0].getAttribute("d");
    assert.equal(el.querySelector('[data-hc-anim-toggle="true"]'), toggle, "toggle button preserved");
    assert.notEqual(afterD, beforeD, "animated curve path updated in place");
    assert.ok(dom.rafQueue.size > 0);

    // Pause stops rAF.
    toggle.dispatchEvent({ type: "click" });
    assert.equal(toggle.getAttribute("aria-pressed"), "false");
    assert.equal(dom.rafQueue.size, 0, "rAF stopped on Pause");

    // Illustration pin click shows .hc-ill-detail and dims sibling pin.
    const nucPin = el.querySelector('[data-region-id="nuc"]');
    const memPin = el.querySelector('[data-region-id="mem"]');
    nucPin.dispatchEvent({ type: "click" });
    assert.equal(nucPin.getAttribute("aria-pressed"), "true");
    assert.ok(memPin.classList.contains("is-dim"));
    const detail = el.querySelector(".hc-ill-detail");
    assert.ok(detail && detail.textContent.includes("Stores DNA."));

    // acceptAsset replaces placeholder with <image> and preserves active region!
    const aRes = canvas.acceptAsset({
      v: 2, request_id: "r1", lesson_id: "l1", element_id: "ill1",
      data_url: SAMPLE_PNG, width: 400, height: 300, elapsed_ms: 210, cached: false,
    });
    assert.equal(aRes.accepted, true);
    dom.flushRaf(620);
    assert.ok(el.querySelector("image.hc-ill-img"));
    assert.ok(el.querySelector(".hc-ill-detail").textContent.includes("Stores DNA."));

    // Reduced motion halts rAF completely.
    reduced = true;
    canvas.updateGeometry();
    dom.flushRaf(640);
    assert.equal(dom.rafQueue.size, 0, "rAF halted under reduced motion");

    canvas.clear();
    assert.equal(dom.rafQueue.size, 0);
    canvas.dispose();
  } finally {
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCaf;
  }
});

test("DOM: vertical hline drag updates param accurately", () => {
  const dom = makeFakeDom();
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCaf = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = dom.win.requestAnimationFrame;
  globalThis.cancelAnimationFrame = dom.win.cancelAnimationFrame;
  try {
    const canvas = rt.createLessonCanvas(dom.host, {
      getSourceIds: () => ["o1"],
      isVerifiedCrop: () => true,
      getViewport: () => ({ width: 1200, height: 800 }),
      getObstacles: () => [],
      prefersReducedMotion: () => true,
    });
    const lesson = {
      v: 2,
      subject: "Vertical drag",
      anchor: "o1",
      beats: [{
        id: "b1", caption: "Drag ceiling.", basis: "illustration",
        elements: [{
          t: "plot", id: "p1",
          x: { min: 0, max: 10 }, y: { min: 0, max: 100 },
          curves: [{ expr: "100 - 10*x" }],
          hlines: [{ at: "P", label: "cap", draggable: true }],
        }],
        interaction: { kind: "drag", id: "d1", prompt: "Cap", param: "P", min: 0, max: 100, step: 10, start: 50, unit: "$" },
      }],
    };
    canvas.accept(envelope(lesson, 1, "complete", true));
    dom.flushRaf(16);

    const handle = canvas.getElement().querySelector('.hc-handle[data-hc-axis="y"]');
    assert.ok(handle, "vertical handle mounted");
    const y0 = parseFloat(handle.getAttribute("data-hc-plot-y0"));
    const y1 = parseFloat(handle.getAttribute("data-hc-plot-y1"));
    assert.ok(y0 > y1, "SVG y0 (min) is lower on screen than y1 (max)");
    // Drag straight to 80% of the way up toward y1 -> P = 80.
    const targetY = y0 + 0.8 * (y1 - y0);
    handle.dispatchEvent({ type: "pointerdown", pointerId: 1, clientX: 80, clientY: targetY });
    assert.equal(canvas.getState().lessons.l1.params.P, 80);
    canvas.dispose();
  } finally {
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCaf;
  }
});

test("placeArtwork renders all 8 shape kinds, bg presets, hex, expr transforms, and region spotlight", () => {
  const artworkLesson = {
    v: 2,
    subject: "Artwork unit test",
    depth: "architecture",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Layered SVG artwork test.",
      basis: "illustration",
      elements: [{
        t: "artwork",
        id: "aw1",
        width: 400,
        height: 280,
        bg: "sky",
        regions: [
          { id: "r1", label: "Core", x: 0.5, y: 0.7, tone: 1, detail: "Hot core." },
          { id: "r2", label: "Top", x: 0.5, y: 0.25, tone: 2, detail: "Top vent.", when: "pressure >= 50" },
        ],
        flows: [
          { from: "r1", to: "r2", label: "rise", tone: 1, speed: "0.5 + pressure / 50", when: "pressure >= 50" },
        ],
        shapes: [
          { id: "s_rect", kind: "rect", x: 0, y: 200, w: 400, h: 80, rx: 4, fill: "#6c584c" },
          { id: "s_poly", kind: "polygon", points: [[80, 200], [200, 70], [320, 200]], fill: 0, stroke: "#333", stroke_width: 2 },
          { id: "s_pline", kind: "polyline", points: [[190, 70], [200, 40], [210, 20]], stroke: "#555", dash: "dashed" },
          { id: "s_path", kind: "path", region: "r1", d: "M 180 200 L 200 100 L 220 200 Z", fill: "#e76f51", opacity: "0.4 + pressure / 200" },
          { id: "s_ell", kind: "ellipse", region: "r1", cx: 200, cy: 230, rx: 50, ry: 20, fill: 1, scale: "0.8 + pressure / 250" },
          { id: "s_cir", kind: "circle", cx: 340, cy: 50, r: 16, fill: "#f4d35e" },
          { id: "s_ln", kind: "line", x1: 20, y1: 250, x2: 120, y2: 265, stroke: 2, dash: "dotted" },
          { id: "s_txt", kind: "text", x: 200, y: 270, text: "Strata", size: 12, anchor: "middle", fill: "#fff" },
        ],
      }],
      interaction: { kind: "drag", id: "d1", prompt: "Pressure", param: "pressure", min: 0, max: 100, step: 25, start: 25 },
    }],
  };

  const state = rt.createLessonState();
  rt.applyLessonUpdate(state, {
    v: 2, request_id: "r-aw", lesson_id: "l-aw", rev: 1, phase: "complete", final: true, lesson: artworkLesson,
  }, { sourceIds: ["o1"], verifiedCrop: true });
  const lowView = rt.computeView(state.lessons["l-aw"]);
  const lowSvg = rt.renderBeatSvg(artworkLesson.beats[0], lowView, { cardWidth: 420 }).svg;
  assert.ok(lowSvg.includes('data-artwork-id="aw1"'));
  assert.ok(lowSvg.includes("<linearGradient"));
  assert.ok(lowSvg.includes("<rect ") && lowSvg.includes("<polygon ") && lowSvg.includes("<polyline "));
  assert.ok(lowSvg.includes("<path ") && lowSvg.includes("<ellipse ") && lowSvg.includes("<circle "));
  assert.ok(lowSvg.includes("<line ") && lowSvg.includes("Strata"));
  assert.ok(lowSvg.includes('data-art-region="r1"'));
  assert.ok(!lowSvg.includes('data-region-id="r2"'), "r2 hidden below pressure 50");
  assert.ok(!lowSvg.includes("hc-ill-flow-group"), "flow hidden below pressure 50");

  rt.reduceLessonEvent(state, { type: "param", lessonId: "l-aw", interactionId: "d1", param: "pressure", value: 75 });
  const highSvg = rt.renderBeatSvg(artworkLesson.beats[0], rt.computeView(state.lessons["l-aw"]), { cardWidth: 420 }).svg;
  assert.ok(highSvg.includes('data-region-id="r2"'), "r2 shown at pressure 75");
  assert.ok(highSvg.includes("hc-ill-flow-group"), "flow shown at pressure 75");
  assert.notEqual(lowSvg, highSvg);

  // Focus composition tracks artwork expressions.
  const focused = rt.composeFocusedBeat({ lesson: artworkLesson }, "b1", lowView);
  assert.equal(focused, null); // already in same beat
  const crossBeat = {
    v: 2, subject: "Cross artwork", depth: "relationship", anchor: "o1",
    beats: [
      { id: "b1", caption: "Drag pressure.", basis: "illustration", elements: [{ t: "text", id: "t1", text: "Intro" }],
        interaction: { kind: "drag", id: "d1", prompt: "Pressure", param: "pressure", min: 0, max: 100, step: 25, start: 50 } },
      { id: "b2", caption: "Volcano.", basis: "illustration",
        elements: [{ t: "artwork", id: "aw2", shapes: [{ kind: "circle", cx: 100, cy: 100, r: 20, scale: "0.8 + pressure / 100" }] }] },
    ],
  };
  const cs = rt.createLessonState();
  rt.applyLessonUpdate(cs, { v: 2, request_id: "rc", lesson_id: "lc", rev: 1, phase: "complete", final: true, lesson: crossBeat },
    { sourceIds: ["o1"], verifiedCrop: true });
  const composed = rt.composeFocusedBeat(cs.lessons.lc, "b1", rt.computeView(cs.lessons.lc));
  assert.ok(composed && composed.elements.some((e) => e.id === "aw2"), "composeFocusedBeat pulls artwork driven by control");
});

test("geology_volcano_artwork and theater_globe_illustration fixtures validate and render cleanly", () => {
  const volcano = JSON.parse(fs.readFileSync(path.join(flagshipDir, "geology_volcano_artwork.json"), "utf8"));
  const globe = JSON.parse(fs.readFileSync(path.join(flagshipDir, "theater_globe_illustration.json"), "utf8"));

  assert.equal(contract.validateLesson(volcano.input, volcano.source_ids, true).ok, true);
  assert.equal(contract.validateLesson(globe.input, globe.source_ids, true).ok, true);

  const vs = rt.createLessonState();
  rt.applyLessonUpdate(vs, { v: 2, request_id: "rv", lesson_id: "lv", rev: 1, phase: "complete", final: true, lesson: volcano.input },
    { sourceIds: volcano.source_ids, verifiedCrop: true });
  const v0 = rt.renderBeatSvg(volcano.input.beats[0], rt.computeView(vs.lessons.lv), { cardWidth: 420, editorial: true }).svg;
  rt.reduceLessonEvent(vs, { type: "param", lessonId: "lv", interactionId: volcano.input.beats[0].interaction.id, param: "pressure", value: 100 });
  const v1 = rt.renderBeatSvg(volcano.input.beats[0], rt.computeView(vs.lessons.lv), { cardWidth: 420, editorial: true }).svg;
  assert.ok(v0.includes('data-artwork-id="'));
  assert.ok(v1.includes("Ash plume"), "eruption plume appears at pressure 100");
  assert.notEqual(v0, v1);

  const gs = rt.createLessonState();
  rt.applyLessonUpdate(gs, { v: 2, request_id: "rg", lesson_id: "lg", rev: 1, phase: "complete", final: true, lesson: globe.input },
    { sourceIds: globe.source_ids, verifiedCrop: true });
  const g0 = rt.renderBeatSvg(globe.input.beats[0], rt.computeView(gs.lessons.lg), { cardWidth: 420, editorial: true }).svg;
  assert.ok(g0.includes('data-ill-placeholder="true"'));
  const assetRes = rt.applyLessonAsset(gs, {
    v: 2, request_id: "rg", lesson_id: "lg",
    element_id: globe.input.beats[0].elements.find((e) => e.t === "illustration").id,
    data_url: "data:image/webp;base64,UklGRh4AAABXRUJQVlA4TBEAAAAvAAAAAAfQ//73v/+BiOh/AAA=",
    width: 640, height: 480, elapsed_ms: 857, cached: false,
  });
  assert.equal(assetRes.accepted, true);
  const g1 = rt.renderBeatSvg(globe.input.beats[0], rt.computeView(gs.lessons.lg), { cardWidth: 420, editorial: true }).svg;
  assert.ok(g1.includes("hc-ill-img"));
  assert.ok(!g1.includes('data-ill-placeholder="true"'));
});
