/*
 * Honeycomb Lens · Intelligent Canvas placement solver (worker D).
 *
 * Pure, deterministic placement: no DOM, no timers, no randomness.
 * Works as a browser global (globalThis.HoneycombCanvasLayout) and as a
 * CommonJS module for Node tests.
 *
 *   solveLayout(viewport, obstacles, scenes) -> placements[]
 *
 * Rules (docs/HONEYCOMB_INTELLIGENT_CANVAS.md, "Placement rules for D, E, F"):
 *   - geometry is already in viewport CSS px (converted once by the caller);
 *   - exclude the menu bar, dock, source selection, active controls, pointer
 *     exclusion area and manually positioned objects;
 *   - generate candidates beside the source, in measured free zones, and along
 *     safe margins;
 *   - among valid placements prefer less occlusion, shorter leaders, fewer
 *     crossings, and less motion, in that order;
 *   - keep a previous valid location unless the user moved it or geometry
 *     forces a change;
 *   - never place over the selection/anchor;
 *   - if nothing readable fits, try a small expandable pin in a clear area;
 *   - if even a pin would obscure content, fall back to the existing dock.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  } else {
    root.HoneycombCanvasLayout = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  var VERSION = 1;

  var DEFAULTS = {
    margin: 12,
    menuBar: 44,
    gap: 12,
    maxCandidates: 260,
    maxObstacles: 400,
    gridCols: 12,
    gridRows: 8,
    pinMaxW: 280,
    pinMinW: 180,
    pinMaxH: 96,
    pinMinH: 48,
    dockStrip: 140,
    dockMinW: 120,
    dockMinH: 32,
    leaderEpsilon: 0.5
  };

  // Obstacle kinds that a card or pin may never overlap.
  var HARD_KINDS = {
    selection: true,
    anchor: true,
    source: true,
    protected: true,
    ocr: true,
    control: true,
    dock: true,
    manual: true,
    userMoved: true,
    card: true
  };

  // Critical protection obstacles. These are reserved BEFORE any list-size
  // limits are applied, so the placement search can never return a rect
  // overlapping them no matter how many obstacles precede them in the input.
  var CRITICAL_KINDS = {
    selection: true,
    anchor: true,
    source: true,
    protected: true
  };

  // Obstacle kinds that are avoided when possible but may be overlapped.
  var SOFT_KINDS = {
    pointer: true,
    soft: true
  };

  function isFiniteNumber(v) {
    return typeof v === 'number' && isFinite(v);
  }

  function isObject(v) {
    return v !== null && typeof v === 'object';
  }

  function clamp(v, lo, hi) {
    if (hi < lo) return lo;
    return Math.min(Math.max(v, lo), hi);
  }

  function normRect(r) {
    if (!isObject(r)) return null;
    var x = isFiniteNumber(r.x) ? r.x : (isFiniteNumber(r.left) ? r.left : NaN);
    var y = isFiniteNumber(r.y) ? r.y : (isFiniteNumber(r.top) ? r.top : NaN);
    var w = isFiniteNumber(r.w) ? r.w : (isFiniteNumber(r.width) ? r.width : NaN);
    var h = isFiniteNumber(r.h) ? r.h : (isFiniteNumber(r.height) ? r.height : NaN);
    if (!isFiniteNumber(x) || !isFiniteNumber(y) || !isFiniteNumber(w) || !isFiniteNumber(h)) return null;
    if (w <= 0 || h <= 0) return null;
    return { x: x, y: y, w: w, h: h };
  }

  function rectsOverlap(a, b, pad) {
    var p = pad || 0;
    return a.x < b.x + b.w + p && a.x + a.w + p > b.x && a.y < b.y + b.h + p && a.y + a.h + p > b.y;
  }

  function overlapArea(a, b) {
    var w = Math.min(a.x + a.w, b.x + b.w) - Math.max(a.x, b.x);
    var h = Math.min(a.y + a.h, b.y + b.h) - Math.max(a.y, b.y);
    return w > 0 && h > 0 ? w * h : 0;
  }

  function rectDistance(a, b) {
    var dx = Math.max(b.x - (a.x + a.w), a.x - (b.x + b.w), 0);
    var dy = Math.max(b.y - (a.y + a.h), a.y - (b.y + b.h), 0);
    return Math.sqrt(dx * dx + dy * dy);
  }

  function nearestPointOnRect(from, r) {
    return {
      x: clamp(from.x, r.x, r.x + r.w),
      y: clamp(from.y, r.y, r.y + r.h)
    };
  }

  function segmentsIntersect(a, b) {
    function orient(p, q, r) {
      var v = (q.y - p.y) * (r.x - q.x) - (q.x - p.x) * (r.y - q.y);
      if (Math.abs(v) < 1e-9) return 0;
      return v > 0 ? 1 : 2;
    }
    function onSeg(p, q, r) {
      return q.x <= Math.max(p.x, r.x) + 1e-9 && q.x >= Math.min(p.x, r.x) - 1e-9 &&
        q.y <= Math.max(p.y, r.y) + 1e-9 && q.y >= Math.min(p.y, r.y) - 1e-9;
    }
    var o1 = orient(a[0], a[1], b[0]);
    var o2 = orient(a[0], a[1], b[1]);
    var o3 = orient(b[0], b[1], a[0]);
    var o4 = orient(b[0], b[1], a[1]);
    if (o1 !== o2 && o3 !== o4) return true;
    if (o1 === 0 && onSeg(a[0], b[0], a[1])) return true;
    if (o2 === 0 && onSeg(a[0], b[1], a[1])) return true;
    if (o3 === 0 && onSeg(b[0], a[0], b[1])) return true;
    if (o4 === 0 && onSeg(b[0], a[1], b[1])) return true;
    return false;
  }

  function segmentIntersectsRect(seg, r) {
    var x1 = seg.x1, y1 = seg.y1, x2 = seg.x2, y2 = seg.y2;
    // Liang-Barsky clipping test.
    var dx = x2 - x1, dy = y2 - y1;
    var p = [-dx, dx, -dy, dy];
    var q = [x1 - r.x, r.x + r.w - x1, y1 - r.y, r.y + r.h - y1];
    var u1 = 0, u2 = 1;
    for (var i = 0; i < 4; i++) {
      if (Math.abs(p[i]) < 1e-12) {
        if (q[i] < 0) return false;
      } else {
        var t = q[i] / p[i];
        if (p[i] < 0) {
          if (t > u2) return false;
          if (t > u1) u1 = t;
        } else {
          if (t < u1) return false;
          if (t < u2) u2 = t;
        }
      }
    }
    return u1 <= u2;
  }

  function normalizeViewport(vp) {
    var v = isObject(vp) ? vp : {};
    var width = isFiniteNumber(v.width) ? v.width : (isFiniteNumber(v.w) ? v.w : 0);
    var height = isFiniteNumber(v.height) ? v.height : (isFiniteNumber(v.h) ? v.h : 0);
    var scale = isFiniteNumber(v.scale) ? v.scale : (isFiniteNumber(v.uiScale) ? v.uiScale : 1);
    if (!(scale > 0)) scale = 1;
    scale = clamp(scale, 1, 2);
    var margin = DEFAULTS.margin;
    var menuBar = Math.max(36, Math.round(DEFAULTS.menuBar * Math.min(scale, 1.25)));
    var gap = Math.max(10, Math.round(DEFAULTS.gap * Math.min(scale, 1.5)));
    return {
      width: width,
      height: height,
      scale: scale,
      margin: margin,
      menuBar: menuBar,
      gap: gap,
      left: margin,
      top: menuBar,
      right: width - margin,
      bottom: height - margin
    };
  }

  function collectObstacles(obstacles, vp) {
    var hard = [];
    var soft = [];
    function add(r, kind) {
      var n = normRect(r);
      if (!n) return;
      var k = typeof kind === 'string' && kind ? kind : (typeof r.kind === 'string' && r.kind ? r.kind : '');
      n.kind = k || 'protected';
      if (SOFT_KINDS[k]) soft.push(n);
      else if (k && !HARD_KINDS[k] && r.hard === false) soft.push(n);
      else hard.push(n);
    }
    if (Array.isArray(obstacles)) {
      for (var i = 0; i < obstacles.length; i++) add(obstacles[i]);
    } else if (isObject(obstacles)) {
      var rects = Array.isArray(obstacles.rects) ? obstacles.rects : [];
      for (var j = 0; j < rects.length; j++) add(rects[j]);
      if (Array.isArray(obstacles.hard)) {
        for (var h = 0; h < obstacles.hard.length; h++) add(obstacles.hard[h], 'protected');
      }
      if (Array.isArray(obstacles.soft)) {
        for (var s = 0; s < obstacles.soft.length; s++) add(obstacles.soft[s], 'soft');
      }
      if (obstacles.selection) add(obstacles.selection, 'selection');
      if (obstacles.dock) add(obstacles.dock, 'dock');
      if (obstacles.pointerExclusion) {
        if (Array.isArray(obstacles.pointerExclusion)) {
          for (var p = 0; p < obstacles.pointerExclusion.length; p++) add(obstacles.pointerExclusion[p], 'pointer');
        } else {
          add(obstacles.pointerExclusion, 'pointer');
        }
      }
    }
    // Reserve critical protection obstacles (selection/anchor/source/
    // protected) first, then clamp the rest to something sane. Critical
    // obstacles are never dropped by the cap, so the search can never
    // place over them regardless of input order or volume.
    var critical = [];
    var other = [];
    for (var r = 0; r < hard.length; r++) {
      if (CRITICAL_KINDS[hard[r].kind]) critical.push(hard[r]);
      else other.push(hard[r]);
    }
    hard = critical.concat(other);
    if (hard.length > DEFAULTS.maxObstacles) {
      hard = critical.concat(other.slice(0, Math.max(0, DEFAULTS.maxObstacles - critical.length)));
    }
    if (soft.length > 100) soft = soft.slice(0, 100);
    return { hard: hard, soft: soft };
  }

  function sceneAnchorRect(scene) {
    if (!scene) return null;
    if (isObject(scene.anchorRect)) return normRect(scene.anchorRect);
    if (isObject(scene.anchor)) return normRect(scene.anchor);
    if (isObject(scene.sourceRect)) return normRect(scene.sourceRect);
    return null;
  }

  function sceneSize(scene) {
    var w = isFiniteNumber(scene.width) && scene.width > 0 ? scene.width : 0;
    var h = isFiniteNumber(scene.height) && scene.height > 0 ? scene.height : 0;
    if (!w && isObject(scene.rect)) {
      var r = normRect(scene.rect);
      if (r) { w = r.w; h = h || r.h; }
    }
    if (!w && Array.isArray(scene.variants) && scene.variants.length) {
      for (var i = 0; i < scene.variants.length; i++) {
        var v = scene.variants[i];
        if (v && v.layout === scene.layout && isFiniteNumber(v.width)) { w = v.width; h = v.height || h; break; }
      }
      if (!w) {
        var first = scene.variants[0];
        if (first && isFiniteNumber(first.width)) { w = first.width; h = first.height || h; }
      }
    }
    return { w: Math.round(w || 360), h: Math.round(h || 280) };
  }

  function previousRectFor(scene, w, h) {
    if (isObject(scene.previousRect)) {
      var r = normRect(scene.previousRect);
      if (r) return { x: r.x, y: r.y, w: isFiniteNumber(scene.previousRect.w) ? scene.previousRect.w : w, h: isFiniteNumber(scene.previousRect.h) ? scene.previousRect.h : h };
    }
    if (scene.pinned && isFiniteNumber(scene.x) && isFiniteNumber(scene.y)) {
      return { x: scene.x, y: scene.y, w: w, h: h };
    }
    if (isFiniteNumber(scene.x) && isFiniteNumber(scene.y) && scene.userMoved) {
      return { x: scene.x, y: scene.y, w: w, h: h };
    }
    return null;
  }

  function inBounds(rect, vp) {
    return rect.x >= vp.left - 0.5 && rect.y >= vp.top - 0.5 &&
      rect.x + rect.w <= vp.right + 0.5 && rect.y + rect.h <= vp.bottom + 0.5;
  }

  function makeLeader(rect, anchor, hard, otherLeaders) {
    if (!anchor) return { leader: 0, crossings: 0, line: null };
    var ac = { x: anchor.x + anchor.w / 2, y: anchor.y + anchor.h / 2 };
    var rc = { x: rect.x + rect.w / 2, y: rect.y + rect.h / 2 };
    var edgeDist = rectDistance(rect, anchor);
    if (edgeDist > DEFAULTS.gap * 1.6) {
      var p1 = nearestPointOnRect(rc, anchor);
      var p2 = nearestPointOnRect(ac, rect);
      var seg = { x1: p1.x, y1: p1.y, x2: p2.x, y2: p2.y };
      var line = [{ x: p1.x, y: p1.y }, { x: p2.x, y: p2.y }];
      var segLen = Math.hypot(p2.x - p1.x, p2.y - p1.y);
      var crossings = 0;
      for (var i = 0; i < hard.length; i++) {
        var o = hard[i];
        if (o.kind === 'selection' || o.kind === 'anchor') continue;
        if (o === anchor) continue;
        if (segmentIntersectsRect(seg, o)) crossings++;
      }
      for (var j = 0; j < otherLeaders.length; j++) {
        if (segmentsIntersect(line, otherLeaders[j])) crossings++;
      }
      return { leader: segLen, crossings: crossings, line: line };
    }
    return { leader: edgeDist, crossings: 0, line: null };
  }

  function evaluateCandidate(c, scene, vp, hard, soft, placed, anchor, prev, otherLeaders) {
    var rect = { x: c.x, y: c.y, w: c.w, h: c.h };
    if (!inBounds(rect, vp)) return null;
    for (var i = 0; i < hard.length; i++) {
      if (rectsOverlap(rect, hard[i], 0)) return null;
    }
    if (anchor && rectsOverlap(rect, anchor, 0)) return null;
    for (var j = 0; j < placed.length; j++) {
      if (rectsOverlap(rect, placed[j], vp.gap)) return null;
    }
    var occlusion = 0;
    for (var s = 0; s < soft.length; s++) occlusion += overlapArea(rect, soft[s]);
    var lead = makeLeader(rect, anchor, hard, otherLeaders);
    var leader = lead.leader;
    if (!anchor) {
      var cx = vp.width / 2, cy = vp.height / 2;
      leader = Math.hypot(rect.x + rect.w / 2 - cx, rect.y + rect.h / 2 - cy) * 0.5;
    }
    var motion = prev ? Math.hypot(rect.x - prev.x, rect.y - prev.y) : 0;
    return {
      kind: 'card',
      layout: c.layout,
      rect: rect,
      leader: lead.line,
      occlusion: occlusion,
      leaderLen: leader,
      crossings: lead.crossings,
      motion: motion,
      reason: c.source
    };
  }

  function better(a, b) {
    if (a.occlusion !== b.occlusion) return a.occlusion < b.occlusion;
    if (Math.abs(a.leaderLen - b.leaderLen) > DEFAULTS.leaderEpsilon) return a.leaderLen < b.leaderLen;
    if (a.crossings !== b.crossings) return a.crossings < b.crossings;
    if (Math.abs(a.motion - b.motion) > DEFAULTS.leaderEpsilon) return a.motion < b.motion;
    if (a.tie !== b.tie) return a.tie < b.tie;
    if (a.rect.y !== b.rect.y) return a.rect.y < b.rect.y;
    if (a.rect.x !== b.rect.x) return a.rect.x < b.rect.x;
    return false;
  }

  function buildCandidates(scene, w, h, vp, anchor, hard, placed) {
    var out = [];
    var seen = {};
    var layout = typeof scene.layout === 'string' && scene.layout ? scene.layout : 'compact';
    function add(x, y, source) {
      if (!isFiniteNumber(x) || !isFiniteNumber(y)) return;
      var rx = Math.round(x), ry = Math.round(y);
      if (rx < vp.left - 0.5 || ry < vp.top - 0.5 || rx + w > vp.right + 0.5 || ry + h > vp.bottom + 0.5) return;
      var key = rx + ',' + ry + ',' + layout;
      if (seen[key]) return;
      seen[key] = true;
      out.push({ x: rx, y: ry, w: w, h: h, layout: layout, source: source, tie: out.length });
    }
    var g = vp.gap;
    if (anchor) {
      var ax = anchor.x, ay = anchor.y, aw = anchor.w, ah = anchor.h;
      // Directly beside the source, preferring aligned top edges.
      add(ax + aw + g, ay, 'beside-right');
      add(ax - g - w, ay, 'beside-left');
      add(ax, ay + ah + g, 'beside-below');
      add(ax, ay - g - h, 'beside-above');
      // Corner-aligned alternatives.
      add(ax + aw + g, ay + ah - h, 'beside-right-bottom');
      add(ax - g - w, ay + ah - h, 'beside-left-bottom');
      add(ax + aw - w, ay + ah + g, 'beside-below-right');
      add(ax + aw - w, ay - g - h, 'beside-above-right');
      add(ax, ay + ah - h, 'beside-overlap-right');
      add(ax + aw - w, ay, 'beside-overlap-left');
      // Offset further from the source on each side (clears nearby labels).
      add(ax + aw + g * 2, ay, 'offset-right');
      add(ax - g * 2 - w, ay, 'offset-left');
      add(ax, ay + ah + g * 2, 'offset-below');
      add(ax, ay - g * 2 - h, 'offset-above');
    }
    // Safe margins.
    var midX = Math.round(vp.left + (vp.right - vp.left - w) / 2);
    var midY = Math.round(vp.top + (vp.bottom - vp.top - h) / 2);
    add(vp.right - w, vp.top, 'margin-top-right');
    add(vp.left, vp.top, 'margin-top-left');
    add(midX, vp.top, 'margin-top');
    add(vp.right - w, vp.bottom - h, 'margin-bottom-right');
    add(vp.left, vp.bottom - h, 'margin-bottom-left');
    add(midX, vp.bottom - h, 'margin-bottom');
    add(vp.right - w, midY, 'margin-right');
    add(vp.left, midY, 'margin-left');
    add(vp.left, vp.top, 'margin-top-left');
    // Around each hard obstacle (in case it is the only blocker).
    for (var i = 0; i < hard.length && i < 60; i++) {
      var o = hard[i];
      add(o.x + o.w + g, o.y, 'around-obstacle-right');
      add(o.x - g - w, o.y, 'around-obstacle-left');
      add(o.x, o.y + o.h + g, 'around-obstacle-below');
      add(o.x, o.y - g - h, 'around-obstacle-above');
      add(o.x + o.w + g, o.y + o.h - h, 'around-obstacle-right-bottom');
      add(o.x - g - w, o.y + o.h - h, 'around-obstacle-left-bottom');
    }
    // Coarse free-space grid (measured free zones).
    var availW = vp.right - vp.left - w;
    var availH = vp.bottom - vp.top - h;
    if (availW >= 0 && availH >= 0) {
      var cols = DEFAULTS.gridCols, rows = DEFAULTS.gridRows;
      for (var r = 0; r <= rows; r++) {
        for (var c = 0; c <= cols; c++) {
          add(vp.left + (availW * c) / cols, vp.top + (availH * r) / rows, 'free-zone');
        }
      }
    }
    if (out.length > DEFAULTS.maxCandidates) out = out.slice(0, DEFAULTS.maxCandidates);
    return out;
  }

  function pinSize(scene, w, h) {
    var pw = Math.min(DEFAULTS.pinMaxW, Math.max(DEFAULTS.pinMinW, Math.min(w, 260)));
    var ph = Math.min(DEFAULTS.pinMaxH, Math.max(DEFAULTS.pinMinH, Math.min(h, 88)));
    if (pw > w) pw = w;
    if (ph > h) ph = h;
    return { w: Math.round(pw), h: Math.round(ph) };
  }

  function findPin(scene, vp, hard, soft, placed, anchor, prev, otherLeaders) {
    var base = sceneSize(scene);
    var ps = pinSize(scene, base.w, base.h);
    var pw = ps.w, ph = ps.h;
    var cands = buildCandidates(scene, pw, ph, vp, anchor, hard, placed);
    // Additional corners for a small pin.
    cands.push({ x: vp.right - pw, y: vp.top, w: pw, h: ph, layout: 'pin', source: 'pin-corner', tie: cands.length });
    cands.push({ x: vp.left, y: vp.bottom - ph, w: pw, h: ph, layout: 'pin', source: 'pin-corner', tie: cands.length });
    var best = null;
    for (var i = 0; i < cands.length; i++) {
      var c = cands[i];
      var rect = { x: c.x, y: c.y, w: pw, h: ph };
      if (!inBounds(rect, vp)) continue;
      var blocked = false;
      for (var h = 0; h < hard.length; h++) {
        if (rectsOverlap(rect, hard[h], 0)) { blocked = true; break; }
      }
      if (blocked) continue;
      if (anchor && rectsOverlap(rect, anchor, 0)) continue;
      for (var p = 0; p < placed.length; p++) {
        if (rectsOverlap(rect, placed[p], Math.min(vp.gap, 8))) { blocked = true; break; }
      }
      if (blocked) continue;
      var occlusion = 0;
      for (var s = 0; s < soft.length; s++) occlusion += overlapArea(rect, soft[s]);
      var lead = makeLeader(rect, anchor, hard, otherLeaders);
      var leaderLen = lead.leader;
      if (!anchor) {
        leaderLen = Math.hypot(rect.x + rect.w / 2 - vp.width / 2, rect.y + rect.h / 2 - vp.height / 2) * 0.5;
      }
      var motion = prev ? Math.hypot(rect.x - prev.x, rect.y - prev.y) : 0;
      var cand = {
        kind: 'pin',
        pin: true,
        layout: 'pin',
        rect: rect,
        pinPoint: { x: rect.x + rect.w, y: rect.y },
        leader: lead.line,
        occlusion: occlusion,
        leaderLen: leaderLen,
        crossings: lead.crossings,
        motion: motion,
        tie: i,
        reason: 'pin-fallback'
      };
      if (!best || better(cand, best)) best = cand;
    }
    return best;
  }

  /* Obstacles a dock-hosted card must still avoid: every hard obstacle
   * except dock geometry itself (the fallback is hosted relative to it). */
  function hardExceptDock(hard, dockObstacle) {
    var out = [];
    for (var i = 0; i < hard.length; i++) {
      if (hard[i].kind === 'dock') continue;
      if (dockObstacle && hard[i] === dockObstacle) continue;
      out.push(hard[i]);
    }
    return out;
  }

  /* Deterministic scan for a dw x dh free rect inside a zone. */
  function freeRectInZone(zone, dw, dh, avoid) {
    var step = 8;
    var maxX = zone.x + zone.w - dw;
    var maxY = zone.y + zone.h - dh;
    if (maxX < zone.x - 0.5 || maxY < zone.y - 0.5) return null;
    var ys = [];
    for (var y = maxY; y >= zone.y; y -= step) ys.push(Math.round(y));
    if (ys[ys.length - 1] > zone.y) ys.push(Math.round(zone.y));
    var xs = [];
    for (var x = zone.x; x <= maxX + 0.5; x += step) xs.push(Math.round(x));
    for (var yi = 0; yi < ys.length; yi++) {
      for (var xi = 0; xi < xs.length; xi++) {
        var rect = { x: xs[xi], y: ys[yi], w: dw, h: dh };
        var ok = true;
        for (var a = 0; a < avoid.length; a++) {
          if (rectsOverlap(rect, avoid[a], 2)) { ok = false; break; }
        }
        if (ok) return rect;
      }
    }
    return null;
  }

  /* Try to fit a dock-hosted card inside one zone, shrinking from the
   * natural size down to a compact dock chip, never overlapping `avoid`. */
  function dockRectInZone(zone, w, h, avoid) {
    if (!(zone.w > 0) || !(zone.h > 0)) return null;
    var relevant = [];
    for (var i = 0; i < avoid.length; i++) {
      if (rectsOverlap(avoid[i], zone, 0)) relevant.push(avoid[i]);
    }
    var minW = Math.min(DEFAULTS.dockMinW, Math.round(zone.w));
    var minH = Math.min(DEFAULTS.dockMinH, Math.round(zone.h));
    var fullW = Math.min(Math.round(w), Math.round(zone.w));
    var fullH = Math.min(Math.round(h), Math.round(zone.h));
    if (fullW < minW || fullH < minH) return null;
    var sizes = [];
    for (var dh = fullH; dh >= minH; dh -= 8) sizes.push([fullW, dh]);
    for (var dw = fullW - 16; dw >= minW; dw -= 16) sizes.push([dw, minH]);
    sizes.push([minW, minH]);
    var seen = {};
    for (var s = 0; s < sizes.length; s++) {
      var sw = Math.max(minW, Math.round(sizes[s][0]));
      var sh = Math.max(minH, Math.round(sizes[s][1]));
      var key = sw + 'x' + sh;
      if (seen[key]) continue;
      seen[key] = true;
      var rect = freeRectInZone(zone, sw, sh, relevant);
      if (rect) return rect;
    }
    return null;
  }

  /* Genuine dock-hosted fallback: placed relative to the dock obstacle,
   * sized to fit, and never overlapping hard obstacles. When nothing
   * readable fits near the dock either, the rect is null: the scene is
   * handed back to the existing dock UI instead of floating over
   * protected content. */
  function dockFallback(scene, w, h, vp, dockObstacle, hard, placed) {
    var avoid = hardExceptDock(hard, dockObstacle);
    for (var p = 0; p < placed.length; p++) avoid.push(placed[p]);
    var zones = [];
    if (dockObstacle) {
      // Strip directly above the dock, aligned with its horizontal extent.
      var zx = Math.max(vp.left, dockObstacle.x);
      var zw = Math.min(vp.right, dockObstacle.x + dockObstacle.w) - zx;
      var zy = vp.top;
      var zh = dockObstacle.y - vp.gap - zy;
      if (zw > 0 && zh > 0) zones.push({ x: zx, y: zy, w: zw, h: zh });
      // The dock's own rect (last resort: hosted inside the dock itself).
      zones.push({ x: dockObstacle.x, y: dockObstacle.y, w: dockObstacle.w, h: dockObstacle.h });
    } else {
      // No dock geometry reported: treat the bottom strip as the dock zone.
      var stripH = Math.min(DEFAULTS.dockStrip, vp.bottom - vp.top);
      zones.push({ x: vp.left, y: vp.bottom - stripH, w: vp.right - vp.left, h: stripH });
    }
    for (var z = 0; z < zones.length; z++) {
      var rect = dockRectInZone(zones[z], w, h, avoid);
      if (rect) {
        return {
          kind: 'dock',
          dock: true,
          expandable: true,
          layout: 'dock',
          rect: rect,
          leader: null,
          occlusion: 0,
          leaderLen: 0,
          crossings: 0,
          motion: 0,
          reason: dockObstacle ? 'dock-hosted' : 'dock-fallback'
        };
      }
    }
    return {
      kind: 'dock',
      dock: true,
      expandable: true,
      layout: 'dock',
      rect: null,
      leader: null,
      occlusion: 0,
      leaderLen: 0,
      crossings: 0,
      motion: 0,
      reason: 'dock-fallback'
    };
  }

  function sceneKey(scene, index) {
    var a = sceneAnchorRect(scene);
    var id = scene && (scene.scene_id || scene.sceneId || scene.id);
    return {
      ay: a ? a.y : Number.MAX_SAFE_INTEGER,
      ax: a ? a.x : Number.MAX_SAFE_INTEGER,
      id: typeof id === 'string' ? id : String(index)
    };
  }

  function compareScenes(a, b) {
    if (a.key.ay !== b.key.ay) return a.key.ay - b.key.ay;
    if (a.key.ax !== b.key.ax) return a.key.ax - b.key.ax;
    if (a.key.id < b.key.id) return -1;
    if (a.key.id > b.key.id) return 1;
    return a.index - b.index;
  }

  /**
   * solveLayout(viewport, obstacles, scenes) -> placements
   *
   * viewport: { width, height, scale? }
   * obstacles: [{x,y,w,h,kind?}] | { rects?, hard?, soft?, selection?, dock?, pointerExclusion? }
   * scenes: [{ scene_id|id, width, height, layout?, anchor?|anchorRect?, previousRect?, x?, y?, pinned?, userMoved?, variants? }]
   * returns: [{ scene_id, kind:'card'|'pin'|'dock', layout, rect:{x,y,w,h}, leader?, pin?, reason? }]
   */
  function solveLayout(viewport, obstacles, scenes) {
    var vp = normalizeViewport(viewport);
    var list = Array.isArray(scenes) ? scenes.filter(isObject) : [];
    if (!vp.width || !vp.height || !list.length) {
      return list.map(function (s) {
        var id = s.scene_id || s.sceneId || s.id;
        return { scene_id: id, kind: 'card', layout: s.layout || 'compact', rect: null, reason: 'no-viewport' };
      });
    }
    var collected = collectObstacles(obstacles, vp);
    var hard = collected.hard.slice();
    var soft = collected.soft.slice();
    var dockObstacle = null;
    if (isObject(obstacles) && isObject(obstacles.dock)) dockObstacle = normRect(obstacles.dock);
    for (var d = 0; d < hard.length; d++) {
      if (hard[d].kind === 'dock') { dockObstacle = hard[d]; break; }
    }

    // Deterministic, insertion-order-independent assignment order.
    var ordered = list.map(function (s, i) { return { scene: s, index: i, key: sceneKey(s, i) }; });
    ordered.sort(compareScenes);

    var placements = [];
    var placed = [];
    var leaders = [];

    for (var k = 0; k < ordered.length; k++) {
      var scene = ordered[k].scene;
      var sid = scene.scene_id || scene.sceneId || scene.id || ('scene-' + k);
      var size = sceneSize(scene);
      var w = size.w, h = size.h;
      var anchor = sceneAnchorRect(scene);
      var prev = previousRectFor(scene, w, h);
      var userMoved = !!(scene.userMoved || scene.pinned);

      // 1. Manually moved scenes stay where the user put them (clamped on-screen).
      if (userMoved && prev) {
        var kept = {
          x: clamp(Math.round(prev.x), vp.left, Math.max(vp.left, vp.right - w)),
          y: clamp(Math.round(prev.y), vp.top, Math.max(vp.top, vp.bottom - h)),
          w: w, h: h
        };
        var keptLead = makeLeader(kept, anchor, hard, leaders);
        var outKept = {
          scene_id: sid,
          kind: 'card',
          layout: scene.layout || 'compact',
          rect: kept,
          leader: keptLead.line,
          reason: 'user-moved'
        };
        placements.push(outKept);
        placed.push(kept);
        if (keptLead.line) leaders.push(keptLead.line);
        continue;
      }

      // 2. Keep a previous valid location when geometry still allows it.
      if (prev && inBounds(prev, vp)) {
        var prevBlocked = false;
        for (var h1 = 0; h1 < hard.length; h1++) {
          if (rectsOverlap(prev, hard[h1], 0)) { prevBlocked = true; break; }
        }
        if (!prevBlocked && anchor && rectsOverlap(prev, anchor, 0)) prevBlocked = true;
        if (!prevBlocked) {
          for (var p1 = 0; p1 < placed.length; p1++) {
            if (rectsOverlap(prev, placed[p1], vp.gap)) { prevBlocked = true; break; }
          }
        }
        if (!prevBlocked) {
          var prevLead = makeLeader(prev, anchor, hard, leaders);
          placements.push({
            scene_id: sid,
            kind: 'card',
            layout: scene.layout || 'compact',
            rect: { x: prev.x, y: prev.y, w: prev.w, h: prev.h },
            leader: prevLead.line,
            reason: 'previous'
          });
          placed.push({ x: prev.x, y: prev.y, w: prev.w, h: prev.h });
          if (prevLead.line) leaders.push(prevLead.line);
          continue;
        }
      }

      // 3. Search card candidates.
      var cands = buildCandidates(scene, w, h, vp, anchor, hard, placed);
      var best = null;
      for (var ci = 0; ci < cands.length; ci++) {
        var ev = evaluateCandidate(cands[ci], scene, vp, hard, soft, placed, anchor, prev, leaders);
        if (!ev) continue;
        ev.tie = ci;
        if (!best || better(ev, best)) best = ev;
      }

      if (best) {
        placements.push({
          scene_id: sid,
          kind: 'card',
          layout: best.layout,
          rect: best.rect,
          leader: best.leader,
          reason: best.reason
        });
        placed.push(best.rect);
        if (best.leader) leaders.push(best.leader);
        continue;
      }

      // 4. Pin fallback in a clear area (expandable once placed).
      var pin = findPin(scene, vp, hard, soft, placed, anchor, prev, leaders);
      if (pin) {
        placements.push({
          scene_id: sid,
          kind: 'pin',
          pin: true,
          expandable: true,
          layout: 'pin',
          rect: pin.rect,
          pinPoint: pin.pinPoint,
          leader: pin.leader,
          reason: 'pin-fallback'
        });
        placed.push(pin.rect);
        if (pin.leader) leaders.push(pin.leader);
        continue;
      }

      // 5. Dock fallback: hosted relative to the dock, never floating over
      // protected content. rect === null means the dock UI hosts the scene.
      var dock = dockFallback(scene, w, h, vp, dockObstacle, hard, placed);
      placements.push({
        scene_id: sid,
        kind: 'dock',
        dock: true,
        expandable: true,
        layout: 'dock',
        rect: dock.rect,
        leader: null,
        reason: dock.reason
      });
    }

    return placements;
  }

  return {
    VERSION: VERSION,
    DEFAULTS: DEFAULTS,
    solveLayout: solveLayout,
    // Exported for tests and other modules.
    rectsOverlap: rectsOverlap,
    overlapArea: overlapArea,
    normalizeViewport: normalizeViewport,
    sceneAnchorRect: sceneAnchorRect,
    sceneSize: sceneSize,
    // Obstacle classification (shared contract with canvas_runtime.js).
    HARD_KINDS: HARD_KINDS,
    SOFT_KINDS: SOFT_KINDS,
    CRITICAL_KINDS: CRITICAL_KINDS
  };
});
