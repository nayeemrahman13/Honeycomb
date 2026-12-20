import test from 'node:test';
import assert from 'node:assert/strict';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const Layout = require('../../canvas_layout.js');

const { solveLayout, rectsOverlap, overlapArea } = (() => {
  const mod = Layout;
  return { solveLayout: mod.solveLayout, rectsOverlap: mod.rectsOverlap, overlapArea: mod.overlapArea };
})();

function byId(placements) {
  const out = {};
  for (const p of placements) out[p.scene_id] = p;
  return out;
}

function assertInside(rect, viewport, scale = 1) {
  const margin = Layout.DEFAULTS.margin;
  const menuBar = Math.max(36, Math.round(Layout.DEFAULTS.menuBar * Math.min(scale, 1.25)));
  assert.ok(rect.x >= margin - 0.5, `left ${rect.x} < ${margin}`);
  assert.ok(rect.y >= menuBar - 0.5, `top ${rect.y} < ${menuBar}`);
  assert.ok(rect.x + rect.w <= viewport.width - margin + 0.5, `right ${rect.x + rect.w} > ${viewport.width - margin}`);
  assert.ok(rect.y + rect.h <= viewport.height - margin + 0.5, `bottom ${rect.y + rect.h} > ${viewport.height - margin}`);
}

test('source protection: never overlaps selection or anchor', () => {
  const viewport = { width: 1440, height: 900 };
  const selection = { x: 400, y: 250, w: 500, h: 200, kind: 'selection' };
  const anchor = { x: 500, y: 300, w: 300, h: 60 };
  const scenes = [{ scene_id: 's1', width: 360, height: 280, anchorRect: anchor }];
  const placements = solveLayout(viewport, { selection, rects: [selection] }, scenes);
  assert.equal(placements.length, 1);
  const p = placements[0];
  assert.equal(p.kind, 'card');
  assert.equal(p.layout, 'compact');
  assert.equal(rectsOverlap(p.rect, selection, 0), false, 'card overlaps selection');
  assert.equal(rectsOverlap(p.rect, anchor, 0), false, 'card overlaps anchor');
  assertInside(p.rect, viewport);
});

test('readable sizes: card keeps measured width and height', () => {
  const viewport = { width: 1280, height: 800 };
  const p = solveLayout(viewport, [], [
    { scene_id: 's1', width: 360, height: 320, layout: 'compact' },
  ])[0];
  assert.equal(p.rect.w, 360);
  assert.equal(p.rect.h, 320);
  assert.ok(p.rect.w >= 280, 'card must stay readable');
});

test('candidates beside the source win over far margins', () => {
  const viewport = { width: 1440, height: 900 };
  const anchor = { x: 600, y: 300, w: 240, h: 40 };
  const p = solveLayout(viewport, [{ x: 600, y: 300, w: 240, h: 40, kind: 'source' }], [
    { scene_id: 's1', width: 360, height: 260, anchorRect: anchor },
  ])[0];
  assert.equal(p.kind, 'card');
  // Right beside the anchor, top aligned.
  assert.equal(p.rect.x, anchor.x + anchor.w + Layout.DEFAULTS.gap);
  assert.equal(p.rect.y, anchor.y);
  assert.equal(rectsOverlap(p.rect, anchor, 0), false);
});

test('pin fallback when no readable card fits but a small clear area exists', () => {
  const viewport = { width: 640, height: 480 };
  const obstacles = [
    { x: 0, y: 44, w: 640, h: 236, kind: 'source' },
    { x: 0, y: 400, w: 640, h: 80, kind: 'source' },
  ];
  const p = solveLayout(viewport, obstacles, [
    { scene_id: 's1', width: 300, height: 200, anchorRect: { x: 40, y: 60, w: 120, h: 30 } },
  ])[0];
  assert.equal(p.kind, 'pin');
  assert.equal(p.pin, true);
  assert.equal(p.layout, 'pin');
  assert.ok(p.rect.w <= Layout.DEFAULTS.pinMaxW);
  assert.ok(p.rect.h <= Layout.DEFAULTS.pinMaxH);
  for (const o of obstacles) assert.equal(rectsOverlap(p.rect, o, 0), false, 'pin overlaps protected content');
  assertInside(p.rect, viewport);
});

test('dock fallback when even a pin would obscure content', () => {
  const viewport = { width: 640, height: 480 };
  const obstacles = [{ x: 0, y: 0, w: 640, h: 480, kind: 'source' }];
  const p = solveLayout(viewport, obstacles, [
    { scene_id: 's1', width: 300, height: 180 },
  ])[0];
  assert.equal(p.kind, 'dock');
  assert.equal(p.dock, true);
  assert.equal(p.layout, 'dock');
  // Nothing readable fits: the scene is handed back to the dock UI instead
  // of floating over protected content.
  assert.equal(p.rect, null);
});

test('dock fallback sits above a dock obstacle when one is present', () => {
  const viewport = { width: 640, height: 480 };
  // Source covers the top; only a 40px-tall strip above the dock stays free
  // (too short for even a 48px pin, but enough for a dock-hosted chip).
  const source = { x: 0, y: 44, w: 640, h: 324, kind: 'source' };
  const dock = { x: 180, y: 420, w: 280, h: 48, kind: 'dock' };
  const p = solveLayout(viewport, { rects: [source, dock], dock }, [
    { scene_id: 's1', width: 300, height: 180 },
  ])[0];
  assert.equal(p.kind, 'dock');
  assert.equal(p.dock, true);
  assert.ok(p.rect, 'expected a dock-hosted rect');
  assert.ok(p.rect.y + p.rect.h <= dock.y, 'dock fallback must sit above the dock');
  assert.equal(rectsOverlap(p.rect, source, 0), false, 'dock fallback overlaps protected content');
  assertInside(p.rect, viewport);
});

test('stable positions when content is added', () => {
  const viewport = { width: 1440, height: 900 };
  const a = { scene_id: 'a', width: 340, height: 260, anchorRect: { x: 500, y: 120, w: 200, h: 40 } };
  const b = { scene_id: 'b', width: 340, height: 260, anchorRect: { x: 500, y: 520, w: 200, h: 40 } };
  const one = byId(solveLayout(viewport, [], [a]));
  const two = byId(solveLayout(viewport, [], [a, b]));
  assert.deepEqual(two.a.rect, one.a.rect, 'first scene moved when a second scene was added');
  assert.equal(rectsOverlap(two.a.rect, two.b.rect, Layout.DEFAULTS.gap), false, 'scenes overlap');
});

test('competing scenes resolve identically in both insertion orders', () => {
  const viewport = { width: 1280, height: 800 };
  const a = { scene_id: 'a', width: 340, height: 260, anchorRect: { x: 420, y: 200, w: 200, h: 40 } };
  const b = { scene_id: 'b', width: 340, height: 260, anchorRect: { x: 430, y: 300, w: 200, h: 40 } };
  const ab = solveLayout(viewport, [], [a, b]);
  const ba = solveLayout(viewport, [], [b, a]);
  assert.deepEqual(ab, ba);
  assert.equal(rectsOverlap(byId(ab).a.rect, byId(ab).b.rect, Layout.DEFAULTS.gap), false);
});

test('viewport matrix at normal and enlarged UI scale', () => {
  const viewports = [
    { width: 1280, height: 800, scale: 1 },
    { width: 1440, height: 900, scale: 1 },
    { width: 2560, height: 1440, scale: 1 },
    { width: 2560, height: 1440, scale: 1.6 },
  ];
  for (const vp of viewports) {
    const selection = { x: 0.3 * vp.width, y: 0.25 * vp.height, w: 0.25 * vp.width, h: 0.2 * vp.height, kind: 'selection' };
    const anchor = { x: 0.35 * vp.width, y: 0.3 * vp.height, w: 0.12 * vp.width, h: 0.03 * vp.height };
    const placements = solveLayout(vp, { selection, rects: [selection] }, [
      { scene_id: 'cache', width: 360, height: 300, anchorRect: anchor },
      { scene_id: 'mask', width: 360, height: 320, anchorRect: { x: 0.5 * vp.width, y: 0.6 * vp.height, w: 0.15 * vp.width, h: 0.03 * vp.height } },
    ]);
    assert.equal(placements.length, 2);
    for (const p of placements) {
      assert.equal(rectsOverlap(p.rect, selection, 0), false, `${p.scene_id} overlaps selection at ${vp.width}x${vp.height}`);
      assertInside(p.rect, vp, vp.scale);
    }
    assert.equal(rectsOverlap(placements[0].rect, placements[1].rect, Layout.DEFAULTS.gap), false);
  }
});

test('narrow margins: small viewport still yields an on-screen card', () => {
  const vp = { width: 520, height: 360 };
  const anchor = { x: 30, y: 120, w: 200, h: 40 };
  const p = solveLayout(vp, [{ x: 30, y: 120, w: 200, h: 40, kind: 'source' }], [
    { scene_id: 's1', width: 320, height: 220, anchorRect: anchor },
  ])[0];
  assert.ok(p.rect, 'placement missing');
  assert.equal(rectsOverlap(p.rect, anchor, 0), false);
  assertInside(p.rect, vp);
});

test('manually moved object is honored and treated as fixed', () => {
  const vp = { width: 1440, height: 900 };
  const moved = { scene_id: 'moved', width: 300, height: 200, x: 980, y: 520, pinned: true };
  const other = { scene_id: 'other', width: 300, height: 200, anchorRect: { x: 980, y: 520, w: 300, h: 200 } };
  const res = byId(solveLayout(vp, [], [moved, other]));
  assert.deepEqual(res.moved.rect, { x: 980, y: 520, w: 300, h: 200 });
  assert.equal(res.moved.reason, 'user-moved');
  assert.equal(rectsOverlap(res.other.rect, res.moved.rect, 0), false, 'other scene placed over moved object');
});

test('user-moved object is clamped back on-screen', () => {
  const vp = { width: 1000, height: 700 };
  const p = solveLayout(vp, [], [
    { scene_id: 'moved', width: 300, height: 200, x: 5000, y: -400, userMoved: true },
  ])[0];
  assert.equal(p.kind, 'card');
  assertInside(p.rect, vp);
});

test('previous valid location is kept', () => {
  const vp = { width: 1440, height: 900 };
  const prev = { x: 850, y: 120, w: 360, h: 280 };
  const p = solveLayout(vp, [], [
    { scene_id: 's1', width: 360, height: 280, anchorRect: { x: 100, y: 100, w: 200, h: 40 }, previousRect: prev },
  ])[0];
  assert.deepEqual(p.rect, prev);
  assert.equal(p.reason, 'previous');
});

test('previous location is abandoned when geometry forces a change', () => {
  const vp = { width: 1440, height: 900 };
  const prev = { x: 500, y: 300, w: 360, h: 280 };
  const selection = { x: 450, y: 260, w: 500, h: 360, kind: 'selection' };
  const p = solveLayout(vp, { selection, rects: [selection] }, [
    { scene_id: 's1', width: 360, height: 280, anchorRect: { x: 500, y: 300, w: 200, h: 40 }, previousRect: prev },
  ])[0];
  assert.equal(rectsOverlap(p.rect, selection, 0), false);
  assert.notDeepEqual(p.rect, prev);
});

test('leader appears only when it clarifies a distant association', () => {
  const vp = { width: 1440, height: 900 };
  const anchor = { x: 600, y: 300, w: 240, h: 40 };
  const near = solveLayout(vp, [], [{ scene_id: 'near', width: 360, height: 260, anchorRect: anchor }])[0];
  assert.equal(near.leader, null, 'adjacent card should not draw a leader');

  // Block every spot near the anchor so the card must go far away.
  const far = solveLayout(vp, [
    { x: anchor.x + anchor.w, y: 0, w: vp.width, h: vp.height, kind: 'source' },
    { x: 0, y: 0, w: anchor.x, h: vp.height, kind: 'source' },
    { x: anchor.x, y: 0, w: anchor.w, h: anchor.y, kind: 'source' },
    { x: anchor.x, y: anchor.y + anchor.h, w: anchor.w, h: vp.height - anchor.y - anchor.h, kind: 'source' },
  ], [{ scene_id: 'far', width: 360, height: 260, anchorRect: anchor }])[0];
  // Everything is blocked -> dock fallback (no leader, still never over the anchor).
  assert.equal(far.kind, 'dock');
  assert.equal(far.leader, null);
});

test('leader line is produced for a valid distant placement', () => {
  const vp = { width: 1440, height: 900 };
  const anchor = { x: 500, y: 300, w: 200, h: 40 };
  // Block all beside candidates around the anchor, leave the right margin free.
  const blockers = [
    { x: 700, y: 0, w: 300, h: 700, kind: 'source' },
    { x: 100, y: 0, w: 400, h: 700, kind: 'source' },
    { x: 500, y: 0, w: 200, h: 300, kind: 'source' },
    { x: 500, y: 340, w: 200, h: 360, kind: 'source' },
  ];
  const p = solveLayout(vp, blockers, [{ scene_id: 's', width: 360, height: 260, anchorRect: anchor }])[0];
  assert.equal(p.kind, 'card');
  assert.equal(rectsOverlap(p.rect, anchor, 0), false);
  assert.ok(Array.isArray(p.leader) && p.leader.length === 2, 'expected a leader for a distant card');
});

test('pointer exclusion is soft: preferred clear, overlap allowed when unavoidable', () => {
  const vp = { width: 1000, height: 700 };
  const anchor = { x: 400, y: 300, w: 200, h: 40 };
  const pointer = { x: 612, y: 300, w: 48, h: 48 };
  const p = solveLayout(vp, { rects: [{ ...anchor, kind: 'source' }], pointerExclusion: pointer }, [
    { scene_id: 's1', width: 360, height: 260, anchorRect: anchor },
  ])[0];
  assert.equal(overlapArea(p.rect, pointer), 0, 'pointer exclusion should be avoided when possible');
});

test('deterministic: repeated calls return identical placements', () => {
  const vp = { width: 1440, height: 900 };
  const scenes = [
    { scene_id: 'a', width: 360, height: 280, anchorRect: { x: 500, y: 200, w: 220, h: 40 } },
    { scene_id: 'b', width: 320, height: 240, anchorRect: { x: 520, y: 480, w: 200, h: 40 } },
  ];
  const obstacles = [{ x: 500, y: 200, w: 220, h: 40, kind: 'source' }, { x: 1100, y: 100, w: 200, h: 400, kind: 'control' }];
  const a = solveLayout(vp, obstacles, scenes);
  const b = solveLayout(vp, obstacles, scenes);
  assert.deepEqual(a, b);
});

test('handles empty or degenerate inputs without throwing', () => {
  assert.deepEqual(solveLayout({ width: 800, height: 600 }, [], []), []);
  const noVp = solveLayout({ width: 0, height: 0 }, [], [{ scene_id: 's', width: 300, height: 200 }]);
  assert.equal(noVp.length, 1);
  assert.equal(noVp[0].rect, null);
  assert.deepEqual(solveLayout({ width: 800, height: 600 }, null, [{ id: 'x', width: 300, height: 200 }]).length, 1);
});

test('regression #13a: fully protected viewport never overlaps the selection', () => {
  // Reproduces the review case: a fully protected 1280x800 viewport used to
  // return a 420x350 free-floating dock fallback at (430,438) covering the
  // selection. Now the solver must never return a rect over the selection.
  const viewport = { width: 1280, height: 800 };
  const selection = { x: 12, y: 44, w: 1256, h: 744, kind: 'selection' };
  const p = solveLayout(viewport, [selection], [
    { scene_id: 's1', width: 420, height: 350, anchorRect: { x: 400, y: 400, w: 200, h: 40 } },
  ])[0];
  if (p.rect) {
    assert.equal(rectsOverlap(p.rect, selection, 0), false, 'placement covers the protected selection');
  } else {
    assert.equal(p.kind, 'dock', 'null rect is only valid for the dock fallback');
    assert.equal(p.dock, true);
  }
  assert.equal(p.kind, 'dock');
  assert.equal(p.rect, null, 'fully protected viewport must hand placement back to the dock');
});

test('regression #13a2: fully protected viewport with a dock never overlaps the selection', () => {
  const viewport = { width: 1280, height: 800 };
  const selection = { x: 12, y: 44, w: 1256, h: 652, kind: 'selection' };
  const dock = { x: 520, y: 740, w: 240, h: 48, kind: 'dock' };
  const p = solveLayout(viewport, [selection, dock], [
    { scene_id: 's1', width: 420, height: 350 },
  ])[0];
  assert.ok(p.rect || p.kind === 'dock', 'solver must return a rect or a dock handoff');
  if (p.rect) {
    assert.equal(rectsOverlap(p.rect, selection, 0), false, 'placement covers the selection');
    if (p.kind !== 'dock') {
      assert.equal(rectsOverlap(p.rect, dock, 0), false, 'non-dock placement overlaps the dock');
    }
  }
});

test('regression #13b: many preceding obstacles still reserve the selection', () => {
  // 40px grid tiling the viewport except one pocket; the selection obstacle
  // arrives LAST (beyond the old 400-obstacle cap, which used to drop it).
  const viewport = { width: 1280, height: 800 };
  const pocket = { x: 500, y: 300, w: 300, h: 200 };
  const obstacles = [];
  for (let cy = 0; cy < 800; cy += 40) {
    for (let cx = 0; cx < 1280; cx += 40) {
      const cell = { x: cx, y: cy, w: 40, h: 40 };
      const insidePocket = cell.x >= 520 && cell.x + 40 <= 800 && cell.y >= 320 && cell.y + 40 <= 480;
      if (!insidePocket) obstacles.push({ ...cell, kind: 'protected' });
    }
  }
  const selection = { ...pocket, kind: 'selection' };
  obstacles.push(selection);
  assert.ok(obstacles.length > 400, 'test must exceed the obstacle cap');
  const p = solveLayout(viewport, obstacles, [
    { scene_id: 's1', width: 300, height: 200, anchorRect: { x: 560, y: 380, w: 160, h: 40 } },
  ])[0];
  if (p.rect) {
    assert.equal(rectsOverlap(p.rect, selection, 0), false, 'placement covers the dropped-by-cap selection');
  } else {
    assert.equal(p.kind, 'dock', 'null rect is only valid for the dock fallback');
  }
});

test('regression #13c: pin fallback is flagged expandable and never exceeds readable bounds', () => {
  const viewport = { width: 640, height: 480 };
  const obstacles = [
    { x: 0, y: 44, w: 640, h: 236, kind: 'source' },
    { x: 0, y: 400, w: 640, h: 80, kind: 'source' },
  ];
  const p = solveLayout(viewport, obstacles, [
    { scene_id: 's1', width: 300, height: 200, anchorRect: { x: 40, y: 60, w: 120, h: 30 } },
  ])[0];
  assert.equal(p.kind, 'pin');
  assert.equal(p.expandable, true, 'pin fallback must be expandable');
  assert.ok(p.rect.w >= Layout.DEFAULTS.pinMinW, 'pin must not shrink below readable width');
  assert.ok(p.rect.h >= Layout.DEFAULTS.pinMinH, 'pin must not shrink below readable height');
});

test('UMD: browser global exposes HoneycombCanvasLayout', () => {
  const fs = require('node:fs');
  const vm = require('node:vm');
  const src = fs.readFileSync(require.resolve('../../canvas_layout.js'), 'utf8');
  const sandbox = { globalThis: {} };
  sandbox.globalThis = sandbox;
  vm.runInNewContext(src, sandbox);
  assert.equal(typeof sandbox.HoneycombCanvasLayout.solveLayout, 'function');
});
