/* Quick Explain runtime tests.
 *
 * Hypothesis B: one inline illustration + the key sentence + at most one
 * control replaces the lesson chrome stack. These tests assert the actual
 * behavior of the opt-in quick presentation in Honeycomb's native WebKit
 * lesson runtime:
 *
 *   - negotiation is per active request, captured safely per lesson/revision,
 *     and the default presentation stays untouched without the adapter;
 *   - the compact view renders one beat, no duplicated title, no nav, depth
 *     tabs, prediction/aha banners or expandable opens;
 *   - both compositions (picture first / sentence first) are addressable;
 *   - solute and water stay distinguishable by shape, not just hue;
 *   - particle counts stay honest across slider changes and the net arrow is
 *     qualitative only (never a measured flow rate);
 *   - prose-only answers keep their sentence and never mount a blank board;
 *   - Escape dismisses, keyboard and reduced motion keep working.
 *
 * The final test drives the real replay page in local WebKit (via the
 * machine's Playwright install and a local fixture) and skips
 * gracefully when either is unavailable. Synthetic fixtures only.
 */

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath, pathToFileURL } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..", "..");
const require = createRequire(import.meta.url);
const rt = require(path.join(root, "lesson_runtime.js"));
const contract = require(path.join(root, "lesson_contract.js"));

const flagshipDir = path.join(root, "fixtures", "canvas", "lesson", "flagship");

function envelope(lesson, rev = 1, ids = {}) {
  return {
    v: 2,
    request_id: ids.request_id || "r1",
    lesson_id: ids.lesson_id || "l1",
    rev,
    phase: "complete",
    final: true,
    lesson,
  };
}

function mount(lesson, opts = {}) {
  const state = rt.createLessonState();
  const res = rt.applyLessonUpdate(state, envelope(lesson), {
    sourceIds: opts.sourceIds || ["o1", "o2"],
    verifiedCrop: true,
    quick: !!opts.quick,
    quickComposition: opts.quickComposition,
  });
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []).slice(0, 300));
  return { state, ls: state.lessons.l1 };
}

function osmosisInput() {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "biology_osmosis_particles.json"), "utf8"));
  return doc.input;
}

/* A synthetic reversed-osmosis lesson: the LEFT side is saltier, so the net
   water arrow must point LEFT — verifying direction is derived from state,
   not hardcoded rightward. */
function reversedOsmosisLesson() {
  return {
    v: 2,
    subject: "Reversed osmosis",
    anchor: "o1",
    beats: [{
      id: "q1",
      caption: "The left side is saltier, so net water drifts left.",
      basis: "source",
      elements: [{
        t: "particles",
        id: "p_rev",
        compartments: [
          { id: "L", label: "Salty left", tone: 1 },
          { id: "R", label: "Fresh right", tone: 0 },
        ],
        membrane: { style: "selective", pores: 4, label: "selective membrane" },
        species: [
          { id: "water", label: "water", radius: 4, tone: 0, crosses: true, counts: ["max(4, 18 - S)", "18"], speed: "1.1" },
          { id: "salt", label: "salt", radius: 9, tone: 1, crosses: false, counts: ["S", "0"], speed: "0.5" },
        ],
        flux: { expr: "-S", label: "net water flow →" },
      }],
      interaction: {
        kind: "drag", id: "x_left", prompt: "Change the salt ions on the left.",
        param: "S", min: 0, max: 16, step: 2, start: 6, unit: " ions",
        readouts: [{ label: "salt on left", expr: "S" }],
      },
    }],
  };
}

function countMarks(svg, tag, species, compartment) {
  const re = new RegExp(
    "<" + tag + ' class="hc-particle" data-particle-species="' + species +
    '" data-compartment="' + compartment + '"', "g");
  return (svg.match(re) || []).length;
}

/* ====================================================================== */
/* 1. Module surface and composition normalization                        */
/* ====================================================================== */

test("quick helpers are exported and composition normalizes to picture|sentence", () => {
  assert.equal(typeof rt.quickCompositionOf, "function");
  assert.equal(typeof rt.quickLessonPlan, "function");
  assert.equal(rt.quickCompositionOf("sentence"), "sentence");
  assert.equal(rt.quickCompositionOf("picture"), "picture");
  assert.equal(rt.quickCompositionOf(undefined), "picture");
  assert.equal(rt.quickCompositionOf("diagram"), "picture");
  assert.equal(rt.quickCompositionOf(null), "picture");
});

/* ====================================================================== */
/* 2. Default untouched                                                    */
/* ====================================================================== */

test("without quick options the lesson state and plan stay untouched", () => {
  const { ls } = mount(osmosisInput());
  assert.equal(ls.quick, false);
  assert.equal(ls.quickComposition, "picture");
  const plan = rt.quickLessonPlan(ls);
  assert.equal(plan.active, false);
  // And the rendered SVG keeps its exact legacy particle markup: circles,
  // no data-shape attributes (the quick shape cue must not leak).
  const view = rt.computeView(ls);
  const out = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 460 });
  assert.ok(out.svg.includes('<circle class="hc-particle" data-particle-species="water"'));
  assert.ok(out.svg.includes('<circle class="hc-particle" data-particle-species="salt"'));
  assert.equal(out.svg.includes('data-shape="square"'), false);
  assert.equal(out.svg.includes('data-shape="circle"'), false);
  assert.equal((out.svg.match(/<rect class="hc-particle"/g) || []).length, 0);
});

test("quickLessonPlan is inactive for empty or missing lesson state", () => {
  assert.equal(rt.quickLessonPlan(null).active, false);
  assert.equal(rt.quickLessonPlan(rt.createLessonState()).active, false);
  // The contract never admits a beat-less lesson; the plan still degrades
  // safely if state is ever shaped that way.
  const { ls } = mount({ v: 2, subject: "One beat", anchor: "o1", beats: [
    { id: "b", caption: "x", basis: "background", elements: [{ t: "text", id: "t", text: "x" }] },
  ] }, { quick: true });
  ls.lesson.beats = [];
  assert.equal(rt.quickLessonPlan(ls).active, false);
});

/* ====================================================================== */
/* 3. Negotiation captured per lesson and revision                         */
/* ====================================================================== */

test("quick mode is captured per lesson and re-negotiated on every accepted revision", () => {
  const state = rt.createLessonState();
  const lesson = osmosisInput();
  const opts = (quick, composition) => ({ sourceIds: ["o1", "o2"], verifiedCrop: true, quick, quickComposition: composition });

  let res = rt.applyLessonUpdate(state, envelope(lesson, 1), opts(true));
  assert.equal(res.accepted, true);
  assert.equal(state.lessons.l1.quick, true);
  assert.equal(state.lessons.l1.quickComposition, "picture");

  // Later revision of the same lesson re-negotiates (here: sentence).
  res = rt.applyLessonUpdate(state, envelope(lesson, 2), opts(true, "sentence"));
  assert.equal(res.accepted, true);
  assert.equal(state.lessons.l1.quick, true);
  assert.equal(state.lessons.l1.quickComposition, "sentence");

  // A revision can also switch quick off again.
  res = rt.applyLessonUpdate(state, envelope(lesson, 3), opts(false));
  assert.equal(res.accepted, true);
  assert.equal(state.lessons.l1.quick, false);

  // Stale revisions are rejected wholesale and never touch the captured mode.
  res = rt.applyLessonUpdate(state, envelope(lesson, 2), opts(true, "sentence"));
  assert.equal(res.accepted, false);
  assert.equal(res.reason, "stale");
  assert.equal(state.lessons.l1.quick, false);

  // A fresh manual request (new lesson id, rev 1) supersedes and captures its
  // own negotiation.
  res = rt.applyLessonUpdate(state, envelope(lesson, 1, { lesson_id: "l2", request_id: "r2" }), opts(true, "sentence"));
  assert.equal(res.accepted, true);
  assert.equal(state.lessons.l2.quick, true);
  assert.equal(state.lessons.l2.quickComposition, "sentence");
});

test("invalid events are rejected before quick state is touched", () => {
  const state = rt.createLessonState();
  const bad = envelope({ v: 2, subject: "Bad", anchor: "nope", beats: [] }, 1);
  bad.v = 1; // wrong envelope version
  const res = rt.applyLessonUpdate(state, bad, { sourceIds: ["o1"], quick: true });
  assert.equal(res.accepted, false);
  assert.equal(state.activeLessonId, null);
});

/* ====================================================================== */
/* 4. Presentation plan                                                    */
/* ====================================================================== */

test("plan: the osmosis quick view is the opening beat with its one control", () => {
  const { ls } = mount(osmosisInput(), { quick: true });
  const plan = rt.quickLessonPlan(ls);
  assert.equal(plan.active, true);
  assert.equal(plan.composition, "picture");
  assert.equal(plan.beatId, "b1");
  assert.equal(plan.showVisual, true);
  assert.equal(plan.showControl, true);
  assert.equal(plan.interactionId, "x_solute");
  // Later beats (mechanism, formal) are excluded from the compact view.
  assert.notEqual(plan.beatId, "b2");
  assert.notEqual(plan.beatId, "b3");

  const sentence = mount(osmosisInput(), { quick: true, quickComposition: "sentence" }).ls;
  assert.equal(rt.quickLessonPlan(sentence).composition, "sentence");
});

test("plan: an element-less opening beat defers to the first beat with content (no blank mounts)", () => {
  // The contract requires the first beat to carry a visible element, so this
  // state cannot arrive through validation — the plan still degrades safely.
  const lesson = {
    v: 2, subject: "Deferred", anchor: "o1",
    beats: [
      { id: "real", caption: "The conduit carries magma upward.", basis: "source",
        elements: [{ t: "node", id: "n1", label: "Chamber", shape: "box", tone: 1 }] },
      { id: "later", caption: "Later.", basis: "background",
        elements: [{ t: "node", id: "n2", label: "Vent", shape: "box", tone: 2 }] },
    ],
  };
  const { ls } = mount(lesson, { quick: true });
  ls.lesson.beats[0].elements = [];
  const plan = rt.quickLessonPlan(ls);
  assert.equal(plan.beatId, "later");
  assert.equal(plan.showVisual, true);
});

test("plan: a prose-only answer keeps its sentence and mounts no visual", () => {
  const lesson = {
    v: 2, subject: "Text only", anchor: "o1",
    beats: [{ id: "t", caption: "A straightforward definition stands alone.", basis: "source",
      elements: [{ t: "text", id: "t1", text: "Assuming equal volumes, the pressures match." }] }],
  };
  const { ls } = mount(lesson, { quick: true });
  const plan = rt.quickLessonPlan(ls);
  assert.equal(plan.active, true);
  assert.equal(plan.beatId, "t");
  // Text elements are content, not chrome: the board carries the prose.
  assert.equal(plan.showVisual, true);
  assert.equal(plan.showControl, false);
  const view = rt.computeView(ls);
  const out = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 460, quick: true });
  assert.ok(/equal volumes/.test(out.svg), "the assumption text renders in the board");

  // An element-less beat (impossible via the contract, possible via state)
  // plans to prose only: the caption carries the answer, nothing blank mounts.
  ls.lesson.beats[0].elements = [];
  const proseOnly = rt.quickLessonPlan(ls);
  assert.equal(proseOnly.showVisual, false);
});

/* ====================================================================== */
/* 5. Shape cues and legend (pure render)                                  */
/* ====================================================================== */

test("quick render: blocked solute is a rounded square, crossing water a circle, legend matches", () => {
  const { ls } = mount(osmosisInput(), { quick: true });
  const view = rt.computeView(ls);
  const out = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 460, quick: true });
  // Solute: square rects carrying the same data contract as circles.
  assert.equal(countMarks(out.svg, "rect", "salt", "salty"), 8);
  assert.ok(out.svg.includes('<rect class="hc-particle" data-particle-species="salt" data-compartment="salty" data-crosses="false"'));
  assert.ok(/<rect class="hc-particle"[^>]*rx="2\.9"/.test(out.svg), "solute squares are rounded");
  // Water: circles, still the crossing species.
  assert.equal(countMarks(out.svg, "circle", "water", "fresh"), 18);
  assert.equal(countMarks(out.svg, "circle", "water", "salty"), 10);
  assert.ok(out.svg.includes('<circle class="hc-particle" data-particle-species="water" data-compartment="fresh" data-crosses="true"'));
  // The legend pairs shape with hue: the salt chip draws a square glyph.
  const saltChip = out.svg.match(/<g data-tone="1">[\s\S]*?salt[\s\S]*?<\/g>/);
  assert.ok(saltChip, "salt legend chip present");
  assert.ok(/<rect /.test(saltChip[0]), "salt legend glyph is a square, not a circle");
  const waterChip = out.svg.match(/<g data-tone="0">[\s\S]*?water[\s\S]*?<\/g>/);
  assert.ok(waterChip && /<circle /.test(waterChip[0]), "water legend glyph stays a circle");
});

/* ====================================================================== */
/* 6. Honest counts, direction and no measured rate across slider states   */
/* ====================================================================== */

test("quick render: true particle counts and qualitative net arrow at every slider state", () => {
  const { ls } = mount(osmosisInput(), { quick: true });
  const beat = ls.lesson.beats[0];
  const states = [
    { solute: 10, salt: 10, waterRight: 8, dir: "right" },
    { solute: 2, salt: 2, waterRight: 16, dir: "right" },
    { solute: 0, salt: 0, waterRight: 18, dir: "balanced" },
    { solute: 10, salt: 10, waterRight: 8, dir: "right" }, // reversible return
  ];
  for (const s of states) {
    ls.params.solute = s.solute;
    const view = rt.computeView(ls);
    const out = rt.renderBeatSvg(beat, view, { cardWidth: 460, quick: true });
    assert.equal(countMarks(out.svg, "rect", "salt", "salty"), s.salt,
      "salt squares on the right at solute=" + s.solute);
    assert.equal(countMarks(out.svg, "circle", "water", "salty"), s.waterRight,
      "water circles on the right at solute=" + s.solute);
    assert.equal(countMarks(out.svg, "circle", "water", "fresh"), 18,
      "left water is constant at solute=" + s.solute);
    const badge = out.svg.match(/<g class="hc-flux-badge" data-flux-dir="([a-z]+)" data-flux-value="(-?[\d.]+)"/);
    assert.ok(badge, "flux badge present at solute=" + s.solute);
    assert.equal(badge[1], s.dir, "net direction at solute=" + s.solute);
    // The badge may carry a value attribute for tests, but its visible text
    // must stay qualitative: a glyph and words, never a number.
    const badgeText = (out.svg.match(/<g class="hc-flux-badge"[\s\S]*?<text[^>]*>([^<]*)<\/text>/) || [])[1] || "";
    assert.ok(/→|←|⇄/.test(badgeText), "direction glyph visible");
    assert.equal(/\d/.test(badgeText), false, "no digits in the net-flow label: " + badgeText);
  }
});

test("quick render: net arrow points LEFT when the left side is saltier (derived, not hardcoded)", () => {
  const { ls } = mount(reversedOsmosisLesson(), { quick: true });
  const view = rt.computeView(ls);
  assert.equal(ls.params.S, 6);
  const out = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 460, quick: true });
  assert.equal(countMarks(out.svg, "rect", "salt", "L"), 6);
  assert.equal(countMarks(out.svg, "circle", "water", "L"), 12);
  assert.equal(countMarks(out.svg, "circle", "water", "R"), 18);
  const badge = out.svg.match(/<g class="hc-flux-badge" data-flux-dir="([a-z]+)"/);
  assert.ok(badge);
  assert.equal(badge[1], "left");
  assert.ok(/←/.test(out.svg), "leftward glyph rendered");
});

/* ====================================================================== */
/* Minimal fake DOM (same technique as lesson_visual_intelligence tests)  */
/* ====================================================================== */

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
    cancelAnimationFrame(id) { rafQueue.delete(id); },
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

function withFakeDom(fn) {
  const dom = makeFakeDom();
  const prevRaf = globalThis.requestAnimationFrame;
  const prevCaf = globalThis.cancelAnimationFrame;
  globalThis.requestAnimationFrame = dom.win.requestAnimationFrame;
  globalThis.cancelAnimationFrame = dom.win.cancelAnimationFrame;
  try {
    return fn(dom);
  } finally {
    globalThis.requestAnimationFrame = prevRaf;
    globalThis.cancelAnimationFrame = prevCaf;
  }
}

function makeCanvas(dom, adapters) {
  return rt.createLessonCanvas(dom.host, Object.assign({
    getSourceIds: () => ["o1", "o2"],
    isVerifiedCrop: () => true,
    getViewport: () => ({ width: 1200, height: 800 }),
    getObstacles: () => [],
    prefersReducedMotion: () => false,
  }, adapters));
}

/* ====================================================================== */
/* 7. DOM: the compact view                                                */
/* ====================================================================== */

test("DOM: quick view renders one beat, one control, no title/nav/tabs/predict/aha/opens", () => {
  withFakeDom((dom) => {
    const canvas = makeCanvas(dom, { isQuickExplain: () => true });
    const res = canvas.accept(envelope(osmosisInput(), 1));
    assert.equal(res.accepted, true);
    dom.flushRaf(16);

    const el = canvas.getElement();
    const card = el.querySelector(".hc-lesson-card");
    assert.ok(card, "card mounted");
    assert.equal(card.getAttribute("data-quick"), "true");
    assert.equal(card.getAttribute("data-quick-composition"), "picture");

    // No duplicated subject title; the card names itself for AT instead.
    assert.equal(el.querySelector(".hc-lesson-subject"), null);
    assert.ok(/Osmosis/.test(card.getAttribute("aria-label") || ""));

    // Chrome that is gone: depth tabs, step navigation, opens, mode switch.
    // (The stub ignores descendant combinators, so count button children.)
    const navButtons = () => el.querySelector(".hc-lesson-nav").children.filter((c) => c.tagName === "BUTTON");
    assert.equal(el.querySelector("[data-depth-filter]"), null);
    assert.equal(navButtons().length, 0);
    assert.equal(el.querySelectorAll(".hc-chip").length, 0);
    assert.equal(el.querySelector(".hc-lesson-mode"), null);
    // Pedagogy extras are gone, even at the state that would trigger aha.
    assert.equal(el.querySelector(".hc-predict"), null);
    assert.equal(el.querySelector(".hc-aha"), null);

    // Exactly one beat visible: the opening beat with its single control.
    const b1 = el.querySelector('[data-beat-id="b1"]');
    const b2 = el.querySelector('[data-beat-id="b2"]');
    const b3 = el.querySelector('[data-beat-id="b3"]');
    assert.ok(b1 && b2 && b3, "all beats stay mounted for stability");
    assert.equal(b1.hidden, false);
    assert.equal(b1.getAttribute("data-quick-composition"), "picture");
    assert.equal(b2.hidden, true);
    assert.equal(b3.hidden, true);
    const holders = el.querySelectorAll(".hc-lesson-controls[data-interaction]");
    assert.equal(holders.length, 1);
    assert.equal(holders[0].getAttribute("data-interaction"), "x_solute");
    assert.ok(b1.querySelector("input.hc-range"), "the one control is the bound slider");
    assert.ok(b1.querySelector(".hc-readout"), "checked readouts stay");

    // Assumptions and vocabulary labels survive (notes render inside the
    // board; unmatched terms stay as chips).
    assert.ok(b1.querySelector(".hc-term-chip"), "vocabulary labels kept");
    const svg = b1.querySelector("svg");
    assert.ok(svg, "visual mounted");
    assert.equal(b1.querySelectorAll('rect.hc-particle[data-shape="square"]').length, 8, "solute squares");
    assert.equal(b1.querySelectorAll('circle.hc-particle[data-particle-species="water"]').length, 28, "water circles");

    // Aha still suppressed after the slider reaches the equilibrium state.
    const range = b1.querySelector(".hc-range");
    range.value = "0";
    range.dispatchEvent({ type: "input" });
    dom.flushRaf(32);
    assert.equal(el.querySelector(".hc-aha"), null);
    assert.equal(b1.querySelectorAll('rect.hc-particle[data-shape="square"]').length, 0);
    assert.equal(b1.querySelectorAll('circle.hc-particle[data-compartment="salty"]').length, 18);

    canvas.dispose();
  });
});

test("DOM: at most one control — later beats' controls unmount in quick view", () => {
  withFakeDom((dom) => {
    const lesson = {
      v: 2, subject: "Two controls", anchor: "o1",
      beats: [
        { id: "s1", caption: "First beat.", basis: "source",
          elements: [{ t: "node", id: "n1", label: "A", shape: "box" }],
          interaction: { kind: "drag", id: "c1", prompt: "First.", param: "P", min: 0, max: 4, step: 1, start: 2 } },
        { id: "s2", caption: "Second beat.", basis: "background",
          elements: [{ t: "node", id: "n2", label: "B", shape: "box" }],
          interaction: { kind: "drag", id: "c2", prompt: "Second.", param: "Q", min: 0, max: 4, step: 1, start: 2 } },
      ],
    };
    const canvas = makeCanvas(dom, { isQuickExplain: () => true });
    assert.equal(canvas.accept(envelope(lesson, 1)).accepted, true);
    dom.flushRaf(16);
    const el = canvas.getElement();
    const holders = el.querySelectorAll(".hc-lesson-controls[data-interaction]");
    assert.equal(holders.length, 1);
    assert.equal(holders[0].getAttribute("data-interaction"), "c1");
    canvas.dispose();
  });
});

test("DOM: adapter string verdict selects the sentence-first composition", () => {
  withFakeDom((dom) => {
    const canvas = makeCanvas(dom, { isQuickExplain: () => "sentence" });
    assert.equal(canvas.accept(envelope(osmosisInput(), 1)).accepted, true);
    dom.flushRaf(16);
    const el = canvas.getElement();
    const card = el.querySelector(".hc-lesson-card");
    assert.equal(card.getAttribute("data-quick"), "true");
    assert.equal(card.getAttribute("data-quick-composition"), "sentence");
    assert.equal(el.querySelector('[data-beat-id="b1"]').getAttribute("data-quick-composition"), "sentence");
    canvas.dispose();
  });
});

test("DOM: renegotiating quick off on a later revision restores the full card", () => {
  withFakeDom((dom) => {
    let quick = true;
    const canvas = makeCanvas(dom, { isQuickExplain: (update) => quick });
    assert.equal(canvas.accept(envelope(osmosisInput(), 1)).accepted, true);
    dom.flushRaf(16);
    const el = canvas.getElement();
    assert.ok(el.querySelector(".hc-lesson-card").hasAttribute("data-quick"));
    assert.equal(el.querySelector(".hc-lesson-subject"), null);

    quick = false;
    assert.equal(canvas.accept(envelope(osmosisInput(), 2)).accepted, true);
    dom.flushRaf(32);
    const card = el.querySelector(".hc-lesson-card");
    assert.equal(card.hasAttribute("data-quick"), false);
    assert.ok(el.querySelector(".hc-lesson-subject"), "subject title back");
    assert.ok(el.querySelector("[data-depth-filter]"), "depth tabs back");
    const navButtons = el.querySelector(".hc-lesson-nav").children.filter((c) => c.tagName === "BUTTON");
    assert.ok(navButtons.length >= 2, "step navigation back: " + navButtons.length);
    assert.equal(el.querySelector('[data-beat-id="b1"]').hasAttribute("data-quick-composition"), false);
    canvas.dispose();
  });
});

test("DOM: prose-only quick answer keeps the sentence; nothing blank mounts", () => {
  withFakeDom((dom) => {
    const lesson = {
      v: 2, subject: "Definition only", anchor: "o1",
      beats: [
        { id: "d1", caption: "Osmosis is the net diffusion of water across a semipermeable membrane.", basis: "source",
          elements: [{ t: "text", id: "t1", text: "Assuming equal volumes and temperature on both sides." }] },
      ],
    };
    const canvas = makeCanvas(dom, { isQuickExplain: () => true });
    assert.equal(canvas.accept(envelope(lesson, 1)).accepted, true);
    dom.flushRaf(16);
    const el = canvas.getElement();
    const beat = el.querySelector('[data-beat-id="d1"]');
    assert.ok(beat, "beat mounted");
    const cap = beat.querySelector(".hc-lesson-caption");
    assert.ok(cap && /net diffusion of water/.test(cap.textContent), "key sentence visible");
    const vis = beat.querySelector(".hc-lesson-visual");
    assert.ok(vis && vis.querySelector("svg"), "the board carries the assumption prose");
    assert.equal(beat.querySelector(".hc-lesson-controls").childNodes.length, 0, "no control without a bound question");

    // Degrade to an element-less beat (state the contract never admits, but
    // the runtime must not blank-mount): repaint removes the board, the
    // sentence stays.
    const ls = canvas.getState().lessons.l1;
    ls.lesson.beats[0].elements = [];
    canvas.updateGeometry();
    dom.flushRaf(32);
    assert.ok(/net diffusion of water/.test(cap.textContent), "sentence survives the repaint");
    assert.equal(beat.querySelector("svg"), null, "no blank board beside the prose");
    canvas.dispose();
  });
});

test("DOM: Escape dismisses the quick view; the full card ignores it", () => {
  withFakeDom((dom) => {
    // Quick: Escape calls onDismiss.
    let dismissed = 0;
    const quick = makeCanvas(dom, { isQuickExplain: () => true, onDismiss: () => { dismissed += 1; } });
    assert.equal(quick.accept(envelope(osmosisInput(), 1)).accepted, true);
    dom.flushRaf(16);
    const card = quick.getElement().querySelector(".hc-lesson-card");
    card.dispatchEvent({ type: "keydown", key: "Escape" });
    assert.equal(dismissed, 1, "Escape dismissed the quick view");
    // A key the card does not own is ignored.
    card.dispatchEvent({ type: "keydown", key: "Enter" });
    assert.equal(dismissed, 1);
    quick.dispose();

    // Default full card: Escape is left to the host.
    let dismissedFull = 0;
    const full = makeCanvas(dom, { onDismiss: () => { dismissedFull += 1; } });
    assert.equal(full.accept(envelope(osmosisInput(), 1)).accepted, true);
    dom.flushRaf(16);
    full.getElement().querySelector(".hc-lesson-card").dispatchEvent({ type: "keydown", key: "Escape" });
    assert.equal(dismissedFull, 0, "full card keeps its existing Escape behavior");
    full.dispose();
  });
});

test("DOM: keyboard slider edits drive the quick view like the full card", () => {
  withFakeDom((dom) => {
    const canvas = makeCanvas(dom, { isQuickExplain: () => true });
    assert.equal(canvas.accept(envelope(osmosisInput(), 1)).accepted, true);
    dom.flushRaf(16);
    const el = canvas.getElement();
    const range = el.querySelector("input.hc-range");
    assert.ok(range, "slider mounted");
    assert.equal(range.getAttribute("aria-label"), "Change the salt ions on the right.");
    // Range input fallback path (no pointer geometry in this stub).
    range.value = "16";
    range.dispatchEvent({ type: "input" });
    dom.flushRaf(32);
    const beat = el.querySelector('[data-beat-id="b1"]');
    assert.equal(canvas.getState().lessons.l1.params.solute, 16);
    assert.equal(beat.querySelectorAll('rect.hc-particle[data-shape="square"]').length, 16);
    assert.equal(beat.querySelectorAll('circle.hc-particle[data-compartment="salty"]').length, 4);
    const readouts = beat.querySelectorAll(".hc-readout").map((r) => r.textContent);
    assert.ok(readouts.some((t) => /salt on right = 16/.test(t)), readouts.join(" | "));
    canvas.dispose();
  });
});

/* ====================================================================== */
/* 8. Real replay page in local WebKit (skips when unavailable)            */
/* ====================================================================== */

const PLAYWRIGHT_PATH = process.env.HONEYCOMB_QUICK_PLAYWRIGHT || "playwright";

async function loadReplayPage(page, base, query) {
  const fixture = JSON.parse(fs.readFileSync(path.join(flagshipDir, "biology_osmosis_particles.json"), "utf8"));
  await page.addInitScript(data => {
    window.__LESSON_FIXTURES__ = { biology_osmosis_particles: data };
  }, fixture);
  await page.goto(base + "/lesson_replay.html" + query);
  await page.waitForFunction(
    () => document.documentElement.getAttribute("data-replay-ready") === "1",
    null,
    { timeout: 20000 }
  );
  return page.evaluate(() => JSON.parse(document.getElementById("replay-probe").textContent));
}

test("replay (WebKit): quick view is compact, honest and legible at 320/448 on light and dark", async (t) => {
  let pw;
  try {
    pw = require(PLAYWRIGHT_PATH);
  } catch (_e) {
    t.skip("playwright module not available at " + PLAYWRIGHT_PATH);
    return;
  }
  let exe = null;
  try { exe = pw.webkit.executablePath(); } catch (_e) {}
  if (!exe || !fs.existsSync(exe)) {
    t.skip("playwright webkit browser not installed");
    return;
  }

  const browser = await pw.webkit.launch();
  const base = pathToFileURL(root).href;
  try {
    /* --- Case A: default untouched without ?quick --- */
    {
      const page = await browser.newPage({ viewport: { width: 900, height: 760 } });
      const data = await loadReplayPage(page, base, "?fixture=biology_osmosis_particles&probe=1");
      const snap = data.snapshot;
      assert.equal(snap.errors.length, 0, JSON.stringify(snap.errors));
      assert.equal(snap.accepted, true);
      assert.equal(snap.quick, false);
      // Mechanism tier default: intuition + mechanism beats keep their buttons.
      assert.equal(snap.stepButtonCount, 2, "full card keeps its step buttons");
      assert.equal(snap.hasDepthSwitch, true);
      assert.ok(snap.headerText.length > 0, "full card shows its subject");
      assert.equal(snap.visibleSvg.some((s) => s.html.includes('data-shape="square"')), false,
        "shape cues stay off outside quick mode");
      await page.close();
    }

    /* --- Case B: quick, picture-first, 448 px, dark --- */
    {
      const page = await browser.newPage({ viewport: { width: 520, height: 760 } });
      const data = await loadReplayPage(page, base, "?fixture=biology_osmosis_particles&quick=1&probe=1&width=448");
      const snap = data.snapshot;
      assert.equal(snap.errors.length, 0, JSON.stringify(snap.errors));
      assert.equal(snap.accepted, true);
      assert.equal(snap.quick, true);
      assert.equal(snap.quickComposition, "picture");
      assert.equal(snap.quickBeatId, "b1");
      assert.equal(snap.stepButtonCount, 0, "no step navigation");
      assert.equal(snap.hasDepthSwitch, false, "no depth tabs");
      assert.equal(snap.hasPredict, false, "no prediction prompt");
      assert.equal(snap.hasAha, false, "no aha banner");
      assert.equal(snap.headerText, "", "no duplicated title");
      assert.equal(snap.beats.filter((b) => b.visible).length, 1, "exactly one visible beat");
      const controls = snap.controls.filter((c) => c.visible);
      assert.equal(controls.length, 1, "at most one control");
      assert.equal(controls[0].interactionId, "x_solute");
      assert.equal(controls[0].inputs.length, 1);
      assert.equal(controls[0].inputs[0].type, "range");
      // Solute squares and water circles — shape independent of hue.
      const counts = await page.evaluate(() => ({
        squares: document.querySelectorAll('.hc-lesson-visual rect.hc-particle[data-particle-species="salt"]').length,
        waters: document.querySelectorAll('.hc-lesson-visual circle.hc-particle[data-particle-species="water"]').length,
        legendSquares: document.querySelectorAll('.hc-lesson-visual g[data-tone="1"] rect').length,
      }));
      assert.equal(counts.squares, 8, "eight solute squares at the opening state");
      assert.equal(counts.waters, 28, "18 + 10 water circles");
      assert.ok(counts.legendSquares >= 1, "legend pairs the square glyph with the salt label");
      // Picture-first geometry: the board sits above the key sentence.
      const order = await compositionOrder(page);
      assert.equal(order, "picture");
      // Nothing clips horizontally and the card never scrolls sideways.
      assert.equal(snap.clipping.horizontal.length, 0, JSON.stringify(snap.clipping.horizontal));
      assert.equal(snap.clipping.cardHorizontalScroll, false);
      // The net-flow cue is qualitative.
      const flux = await page.evaluate(() => {
        const b = document.querySelector(".hc-flux-badge");
        return b ? { dir: b.getAttribute("data-flux-dir"), text: b.textContent } : null;
      });
      assert.ok(flux, "net arrow at the membrane");
      assert.equal(flux.dir, "right");
      assert.equal(/\d/.test(flux.text), false, "no measured rate in the net-flow label");
      // Keyboard: the slider is focusable and arrow keys edit it.
      await page.focus(".hc-range");
      await page.keyboard.press("ArrowRight");
      await page.waitForTimeout(120);
      const solute = await page.evaluate(() => {
        const st = window.__replay.canvas.getState();
        return st.lessons[st.activeLessonId].params.solute;
      });
      assert.equal(solute, 10, "arrow key moved the slider one step");
      // Escape dismisses the quick view.
      await page.keyboard.press("Escape");
      await page.waitForTimeout(80);
      const cards = await page.evaluate(() => document.querySelectorAll("#lesson-host .hc-lesson-card").length);
      assert.equal(cards, 0, "Escape dismissed the quick card");
      await page.close();
    }

    /* --- Case C: quick, sentence-first, 448 px --- */
    {
      const page = await browser.newPage({ viewport: { width: 520, height: 760 } });
      const data = await loadReplayPage(page, base, "?fixture=biology_osmosis_particles&quick=1&composition=sentence&probe=1&width=448");
      const snap = data.snapshot;
      assert.equal(snap.errors.length, 0, JSON.stringify(snap.errors));
      assert.equal(snap.quickComposition, "sentence");
      const order = await compositionOrder(page);
      assert.equal(order, "sentence", "the sentence leads, the drawing follows");
      await page.close();
    }

    /* --- Case D: quick at 320 px on a light page, reduced motion --- */
    {
      const page = await browser.newPage({ viewport: { width: 360, height: 760 } });
      const data = await loadReplayPage(page, base, "?fixture=biology_osmosis_particles&quick=1&probe=1&width=320&surface=light&motion=0");
      const snap = data.snapshot;
      assert.equal(snap.errors.length, 0, JSON.stringify(snap.errors));
      assert.equal(snap.quick, true);
      assert.equal(snap.quickBeatId, "b1");
      assert.equal(snap.clipping.horizontal.length, 0, JSON.stringify(snap.clipping.horizontal));
      assert.equal(snap.clipping.cardHorizontalScroll, false);
      assert.equal(snap.clipping.pageOverflow, false);
      // Reduced motion paints the seeded positions: the shape cues survive.
      const squares = await page.evaluate(() =>
        document.querySelectorAll('.hc-lesson-visual rect.hc-particle[data-particle-species="salt"]').length);
      assert.equal(squares, 8);
      await page.close();
    }

    /* --- Case E: slider changes keep true counts, direction and motion --- */
    {
      const page = await browser.newPage({ viewport: { width: 520, height: 760 } });
      const actions = encodeURIComponent(JSON.stringify([
        { type: "change", control: "x_solute", value: 0 },
        { type: "change", control: "x_solute", value: 16 },
        { type: "change", control: "x_solute", value: 10 },
      ]));
      const data = await loadReplayPage(page, base,
        "?fixture=biology_osmosis_particles&quick=1&probe=1&width=448&actions=" + actions);
      assert.equal(data.errors.length, 0, JSON.stringify(data.errors));
      const stages = data.trace.filter((s) => s.stage && s.stage.indexOf("change") === 0);
      assert.equal(stages.length, 3);
      const expect = [
        { solute: 0, salt: 0, waterRight: 18, dir: "balanced" },
        { solute: 16, salt: 16, waterRight: 4, dir: "right" },
        { solute: 10, salt: 10, waterRight: 8, dir: "right" },
      ];
      stages.forEach((snap, i) => {
        const svg = snap.visibleSvg[0];
        assert.ok(svg, "stage " + i + " has a visible board");
        const salts = (svg.html.match(/<rect class="hc-particle" data-particle-species="salt" data-compartment="salty"/g) || []).length;
        const waters = (svg.html.match(/<circle class="hc-particle" data-particle-species="water" data-compartment="salty"/g) || []).length;
        assert.equal(snap.params.solute, expect[i].solute, "stage " + i + " param");
        assert.equal(salts, expect[i].salt, "stage " + i + " true solute count");
        assert.equal(waters, expect[i].waterRight, "stage " + i + " true water count");
        const dir = (svg.html.match(/<g class="hc-flux-badge" data-flux-dir="([a-z]+)"/) || [])[1];
        assert.equal(dir, expect[i].dir, "stage " + i + " net direction");
      });
      // Motion survives the slider edits: water keeps jiggling afterwards.
      const pos = async () => page.evaluate(() =>
        Array.from(document.querySelectorAll('.hc-particle[data-particle-species="water"]'))
          .slice(0, 6)
          .map((e) => (e.getAttribute("cx") || e.getAttribute("x")) + "," + (e.getAttribute("cy") || e.getAttribute("y"))));
      const a = await pos();
      await page.waitForTimeout(400);
      const b = await pos();
      assert.notDeepEqual(a, b, "particles still move after slider changes");
      await page.close();
    }
  } finally {
    await browser.close().catch(() => {});
  }
}, { timeout: 120000 });

async function compositionOrder(page) {
  return page.evaluate(() => {
    const beat = document.querySelector(".hc-lesson-beat:not([hidden])");
    if (!beat) return "none";
    const cap = beat.querySelector(".hc-lesson-caption");
    const vis = beat.querySelector(".hc-lesson-visual");
    if (!cap || !vis) return "none";
    return cap.offsetTop < vis.offsetTop ? "sentence" : "picture";
  });
}

test("quick plot shows dashed legend swatch and numeric y-axis ticks", () => {
  const lesson = {
    v: 2,
    subject: "Waves",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Equal waves cancel.",
      basis: "illustration",
      elements: [{
        t: "plot",
        id: "w_in",
        x: { min: 0, max: 1, label: "position" },
        y: { min: -2.2, max: 2.2, label: "height" },
        curves: [
          { expr: "sin(6.283185*x)", label: "wave 1" },
          { expr: "sin(6.283185*x + 3.141593)", label: "wave 2", style: "dashed" },
        ],
      }],
    }],
  };
  const { ls } = mount(lesson, { quick: true });
  const view = rt.computeView(ls);
  const ed = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 320, editorial: true, quick: true }).svg;
  assert.ok(ed.includes('class="hc-q-ytick"'), "editorial quick plot emits numeric y-axis ticks");
  assert.ok(ed.includes(">2.2</text>") && ed.includes(">0</text>") && ed.includes(">-2.2</text>"));
  assert.ok(ed.includes('stroke-dasharray="4 2.5"'), "dashed curve gets dashed legend swatch");
  const leg = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 320, quick: true }).svg;
  assert.ok(leg.includes('stroke-dasharray="4 2.5"'), "legacy plot dashed curve gets dashed legend swatch");
  // Non-quick editorial plot stays free of hc-q-ytick.
  const normal = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 320, editorial: true, quick: false }).svg;
  assert.equal(normal.includes('class="hc-q-ytick"'), false);
});

test("quick storyboard uses plain listener status labels and omits unset pills", () => {
  const asideDoc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "quick_aside.json"), "utf8"));
  const { ls } = mount(asideDoc.input, { quick: true, sourceIds: asideDoc.source_ids });
  const view = rt.computeView(ls);
  const svg = rt.renderBeatSvg(ls.lesson.beats[0], view, { cardWidth: 320, quick: true }).svg;
  assert.ok(svg.includes(">hears it</text>"));
  assert.ok(svg.includes(">cannot hear</text>"));
  assert.ok(svg.includes('data-status="hidden"'));
  assert.ok(svg.includes('stroke-dasharray="5 3"'));

  const neutral = {
    v: 2,
    subject: "Two accounts",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Two accounts differ.",
      basis: "source",
      elements: [{
        t: "storyboard",
        id: "sb",
        layout: "split",
        panels: [
          { id: "p1", title: "Memoir", speech: "Blames lantern." },
          { id: "p2", title: "Inquest", speech: "Blames boiler." },
        ],
      }],
    }],
  };
  const { ls: nls } = mount(neutral, { quick: true });
  const nsvg = rt.renderBeatSvg(nls.lesson.beats[0], rt.computeView(nls), { cardWidth: 320, quick: true }).svg;
  assert.equal(nsvg.includes(">hears it</text>"), false);
  assert.equal(nsvg.includes(">known</text>"), false);
});

test("quick horizontal bars stage renders zero line, labels and values at 320px", () => {
  const lesson = {
    v: 2,
    subject: "Rain",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Bergen gets five times Kirkenes.",
      basis: "source",
      elements: [{
        t: "stage",
        id: "bars",
        width: 360,
        height: 112,
        objects: [
          { id: "bars_unit", kind: "label", x: 180, y: 16, label: "mm/yr", tone: 0 },
          { id: "bars_zero", kind: "rect", x: 106, y: 68, w: 2.5, h: 68, tone: 0 },
          { id: "lbl_0", kind: "label", x: 96, y: 43, label: "Bergen", tone: 3 },
          { id: "bar_0", kind: "bar", x: 201, y: 43, w: 190, h: 18, tone: 3, style: "dashed" },
          { id: "val_0", kind: "label", x: 304, y: 43, label: "2250", tone: 3 },
          { id: "lbl_1", kind: "label", x: 96, y: 77, label: "Kirkenes", tone: 0 },
          { id: "bar_1", kind: "bar", x: 125, y: 77, w: 38, h: 18, tone: 0, style: "solid" },
          { id: "val_1", kind: "label", x: 152, y: 77, label: "450", tone: 0 },
        ],
      }],
    }],
  };
  const { ls } = mount(lesson, { quick: true });
  const svg = rt.renderBeatSvg(ls.lesson.beats[0], rt.computeView(ls), { cardWidth: 320, quick: true }).svg;
  assert.ok(svg.includes("mm/yr") && svg.includes("Bergen") && svg.includes("2250") && svg.includes("450"));
  assert.ok(svg.includes("-bh-3"), "dashed stage bar renders diagonal hatch pattern");
  assert.ok(svg.includes('stroke-dasharray="4 2"'), "dashed stage bar renders dashed stroke");
  assert.ok(svg.includes(">0</text>"), "zero baseline tick label rendered");
});

test("quick particles reserve flux header lane, hatch blocked solute, and update live free-water share", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "quick_osmosis.json"), "utf8"));
  const { ls } = mount(doc.input, { quick: true, sourceIds: doc.source_ids });
  const beat = ls.lesson.beats[0];
  const expected = [
    [10, "85", "52"],
    [2, "85", "85"],
    [0, "85", "100"],
  ];
  for (const [sVal, leftPct, rightPct] of expected) {
    ls.params.S = sVal;
    const svg = rt.renderBeatSvg(beat, rt.computeView(ls), { cardWidth: 448, editorial: true, quick: true }).svg;
    const fluxRectY = Number((svg.match(/<g class="hc-flux-badge"[\s\S]*?<rect[^>]*y="([\d.]+)"/) || [])[1]);
    const boundsRaw = (svg.match(/data-comp-bounds="([^"]+)"/) || [])[1] || "";
    const bounds = JSON.parse(boundsRaw.replace(/&quot;/g, '"'));
    assert.ok(fluxRectY + 18 <= bounds[0].y, "flux badge stays strictly above tank border");
    assert.ok(svg.includes("-sol-"), "blocked solute uses diagonal hatch pattern");
    assert.ok(svg.includes('class="hc-particles-share"'), "free-water share strip rendered");
    assert.ok(svg.includes(`data-share-pct="${leftPct}"`), `left share ${leftPct}% at S=${sVal}`);
    assert.ok(svg.includes(`data-share-pct="${rightPct}"`), `right share ${rightPct}% at S=${sVal}`);
    const badgeText = (svg.match(/<g class="hc-flux-badge"[\s\S]*?<text[^>]*>([^<]*)<\/text>/) || [])[1] || "";
    assert.equal(/\d/.test(badgeText), false, "flux badge stays digit-free");
  }
});

test("quick cutaway artwork renders right-margin callout rail ordered 1->2->3 with centered chevrons", () => {
  const doc = JSON.parse(fs.readFileSync(path.join(flagshipDir, "quick_conduit.json"), "utf8"));
  for (const width of [320, 448]) {
    const { ls } = mount(doc.input, { quick: true, sourceIds: doc.source_ids });
    const svg = rt.renderBeatSvg(ls.lesson.beats[0], rt.computeView(ls), { cardWidth: width, editorial: true, quick: true }).svg;
    assert.ok(svg.includes('data-rail-rank="1"') && svg.includes('data-rail-rank="2"') && svg.includes('data-rail-rank="3"'));
    assert.ok(svg.includes('data-rail-focus="true"'), "queried landmark card highlighted");
    assert.ok(svg.includes('class="hc-ill-anchor"'), "non-occluding anchor dots rendered");
    assert.ok(svg.includes('data-flow-style="chevron"'), "vertical conduit flow uses centered internal chevrons");
    // Top-to-bottom spatial order: crater (1) -> conduit (2) -> chamber (3).
    const r1 = (svg.match(/data-region-id="([^"]+)"[^>]*data-rail-rank="1"/) || [])[1];
    const r2 = (svg.match(/data-region-id="([^"]+)"[^>]*data-rail-rank="2"/) || [])[1];
    const r3 = (svg.match(/data-region-id="([^"]+)"[^>]*data-rail-rank="3"/) || [])[1];
    assert.deepEqual([r1, r2, r3], ["crater", "conduit", "chamber"]);
  }
});

test("neutral quick contrast storyboard uses dual diamond/circle encoding and compact accent stripe", () => {
  const neutral = {
    v: 2,
    subject: "Before and after",
    anchor: "o1",
    beats: [{
      id: "b1",
      caption: "Moved from direct stream to compact brief.",
      basis: "source",
      elements: [{
        t: "storyboard",
        id: "sb",
        layout: "split",
        panels: [
          { id: "p1", title: "Before", speech: "Streams raw SVG." },
          { id: "p2", title: "Now", speech: "Local compilers build SVG." },
        ],
      }],
    }],
  };
  const { ls } = mount(neutral, { quick: true });
  const svg = rt.renderBeatSvg(ls.lesson.beats[0], rt.computeView(ls), { cardWidth: 448, quick: true }).svg;
  assert.ok(svg.includes('data-contrast-marker="diamond"'));
  assert.ok(svg.includes('data-contrast-marker="circle"'));
  assert.ok(svg.includes('stroke-dasharray="5 3"'));
  assert.equal(svg.includes('height="26"'), false, "no empty 26px header bar");
});

test("DOM: resolveCaption updates caption_states declaratively and sets aria-live", () => {
  function runCase(lesson, check) {
    withFakeDom((dom) => {
      const canvas = makeCanvas(dom, { isQuickExplain: () => true });
      assert.equal(canvas.accept(envelope(lesson, 1)).accepted, true);
      dom.flushRaf(16);
      check(dom, canvas.getElement(), canvas);
      canvas.dispose();
    });
  }

  // 1. split: KV heads
  const kvLesson = {
    v: 2, subject: "KV split", anchor: "o1",
    beats: [{
      id: "b1", caption: "Opening KV caption.", basis: "source", sources: ["o1"],
      elements: [{
        t: "partition", id: "pt", items: 8, itemLabel: "query heads", groupLabel: "KV heads",
        groups: { param: "g", start: 2, choices: [1, 2, 4, 8] },
        readouts: [{ label: "per group", expr: "8 / g" }],
      }],
      caption_states: [
        { when: "g == 1", text: "Share 8 query heads with 1 KV head. Each KV head gets 8." },
        { text: "Share 8 query heads among {{g}} KV heads. Each KV head gets {{8 / g}}." },
      ],
    }],
  };
  runCase(kvLesson, (dom, el) => {
    const cap = el.querySelector(".hc-lesson-caption");
    assert.equal(cap.getAttribute("aria-live"), "polite");
    assert.equal(cap.textContent, "Share 8 query heads among 2 KV heads. Each KV head gets 4.");
    const btn1 = el.querySelectorAll("button").find((b) => (b.textContent || "").trim() === "1 KV head");
    assert.ok(btn1, "1 KV head button exists");
    btn1.dispatchEvent({ type: "click" });
    dom.flushRaf(32);
    assert.equal(el.querySelector(".hc-lesson-caption").textContent, "Share 8 query heads with 1 KV head. Each KV head gets 8.");
  });

  // 2. osmosis (sugar)
  const osmLesson = {
    v: 2, subject: "Osmosis", anchor: "o1",
    beats: [{
      id: "b1", caption: "Initial sugar caption.", basis: "illustration", sources: ["o1"],
      elements: [{
        t: "particles", id: "pt1",
        compartments: [{ id: "left", label: "left compartment", tone: 0 }, { id: "right", label: "right compartment", tone: 1 }],
        membrane: { style: "selective", pores: 4, label: "semipermeable" },
        species: [
          { id: "w", label: "water", radius: 4, tone: 0, crosses: true, counts: ["11", "11"], speed: "1.2" },
          { id: "s", label: "solute", radius: 7, tone: 2, crosses: false, counts: ["2", "S"], speed: "0.7" },
        ],
        flux: { expr: "(S > 2) - (S < 2)", label: "net water movement" },
      }],
      caption_states: [
        { when: "S == 2", text: "Both sides have equal sugar (2). Water crosses equally both ways, with no net flow." },
        { when: "S > 2", text: "Only water can cross (sugar cannot). Net water moves from left to right toward more sugar ({{S}} vs 2)." },
        { text: "Only water can cross (sugar cannot). Net water moves from right to left toward more sugar (2 vs {{S}})." },
      ],
      interaction: { kind: "drag", id: "x1", prompt: "Drag solute.", param: "S", min: 0, max: 10, step: 1, start: 10 },
    }],
  };
  runCase(osmLesson, (dom, el) => {
    assert.ok(el.querySelector(".hc-lesson-caption").textContent.includes("left to right toward more sugar (10 vs 2)"));
    const range = el.querySelectorAll("input").find((i) => i.type === "range" || i.getAttribute("type") === "range");
    assert.ok(range, "osmosis range slider exists");
    range.value = "2"; range.dispatchEvent({ type: "input" });
    dom.flushRaf(32);
    assert.ok(el.querySelector(".hc-lesson-caption").textContent.includes("equal sugar (2)"));
    range.value = "0"; range.dispatchEvent({ type: "input" });
    dom.flushRaf(48);
    assert.ok(el.querySelector(".hc-lesson-caption").textContent.includes("right to left toward more sugar (2 vs 0)"));
  });

  // 3. wave_amp custom labels
  const ampLesson = {
    v: 2, subject: "Wave amp", anchor: "o1",
    beats: [{
      id: "b1", caption: "Red is taller.", basis: "illustration", sources: ["o1"],
      elements: [{
        t: "plot", id: "amplitudes",
        x: { min: 0, max: 1, label: "time" }, y: { min: -3.4, max: 3.4, label: "displacement" },
        curves: [{ expr: "ratio*sin(12.566370614359172*x)", label: "Red wave" }, { expr: "sin(12.566370614359172*x)", label: "Blue wave", style: "dashed" }],
      }],
      caption_states: [
        { when: "abs(ratio - 1) < 0.001", text: "Red wave and Blue wave have equal amplitude." },
        { when: "abs(ratio - 2) < 0.001", text: "Red wave has twice the amplitude of Blue wave." },
        { text: "Red wave has {{ratio}}× the amplitude of Blue wave." },
      ],
      interaction: { kind: "drag", id: "amplitude_ratio", prompt: "Drag ratio.", param: "ratio", min: 0.5, max: 3, step: 0.5, start: 2 },
    }],
  };
  runCase(ampLesson, (dom, el) => {
    assert.equal(el.querySelector(".hc-lesson-caption").textContent, "Red wave has twice the amplitude of Blue wave.");
    const range = el.querySelectorAll("input").find((i) => i.type === "range" || i.getAttribute("type") === "range");
    assert.ok(range, "wave_amp range slider exists");
    range.value = "1"; range.dispatchEvent({ type: "input" });
    dom.flushRaf(32);
    assert.equal(el.querySelector(".hc-lesson-caption").textContent, "Red wave and Blue wave have equal amplitude.");
    range.value = "3"; range.dispatchEvent({ type: "input" });
    dom.flushRaf(48);
    assert.equal(el.querySelector(".hc-lesson-caption").textContent, "Red wave has 3× the amplitude of Blue wave.");
  });

  // 4. static lesson without caption_states stays untouched
  const plainLesson = {
    v: 2, subject: "Plain", anchor: "o1",
    beats: [{
      id: "b1", caption: "Original static caption.", basis: "source", sources: ["o1"],
      elements: [{ t: "note", id: "n1", target: "$caption", text: "Note.", style: "margin" }],
    }],
  };
  runCase(plainLesson, (_dom, el) => {
    const cap = el.querySelector(".hc-lesson-caption");
    assert.equal(cap.textContent, "Original static caption.");
    assert.equal(cap.getAttribute("aria-live"), null);
  });
});

test("DOM: threshold slider updates both artwork pointer transform/when and caption_states", () => {
  withFakeDom((dom) => {
    const lesson = {
      v: 2, subject: "CC threshold", anchor: "o1",
      beats: [{
        id: "b1", caption: "CC holds up to 42%, then breaks.", basis: "source", sources: ["o1"],
        elements: [{
          t: "artwork", id: "threshold_axis", width: 320, height: 134, bg: "none",
          shapes: [
            { kind: "rect", x: 24, y: 58, w: 114.24, h: 22, rx: 4, fill: 0, opacity: 0.72, stroke: "none" },
            { kind: "rect", x: 138.24, y: 58, w: 157.76, h: 22, rx: 4, fill: 1, opacity: 0.72, stroke: "none" },
            { kind: "circle", id: "ptr_lo", cx: 24, cy: 69, r: 7, fill: 0, stroke: "#FFFFFF", stroke_width: 2, when: "v <= 42", dx: "v * 2.72" },
            { kind: "circle", id: "ptr_hi", cx: 24, cy: 69, r: 7, fill: 1, stroke: "#FFFFFF", stroke_width: 2, when: "v > 42", dx: "v * 2.72" },
          ],
        }],
        caption_states: [
          { when: "v <= 42", text: "At {{v}}% (≤ 42%): CC holds." },
          { text: "At {{v}}% (> 42%): CC breaks." },
        ],
        interaction: {
          kind: "drag", id: "threshold_v", param: "v", min: 0, max: 100, step: 1, start: 21, unit: "%",
          prompt: "Drag Damage across 42%.", readouts: [{ label: "Damage", expr: "v" }],
        },
      }],
    };
    const canvas = makeCanvas(dom, { isQuickExplain: () => true });
    assert.equal(canvas.accept(envelope(lesson, 1)).accepted, true);
    dom.flushRaf(16);
    const el = canvas.getElement();
    assert.equal(el.querySelector(".hc-lesson-caption").textContent, "At 21% (≤ 42%): CC holds.");
    const svg1 = rt.renderBeatSvg(lesson.beats[0], { params: { v: 21 }, gated: {}, visible: { threshold_axis: true }, highlighted: {} }, { cardWidth: 320, quick: true }).svg;
    assert.ok(svg1.includes('data-shape-id="ptr_lo"'));
    assert.ok(!svg1.includes('data-shape-id="ptr_hi"'));
    assert.ok(svg1.includes("translate(57.12 0.00)"));

    const range = el.querySelectorAll("input").find((i) => i.type === "range" || i.getAttribute("type") === "range");
    assert.ok(range, "threshold range slider exists");
    range.value = "60"; range.dispatchEvent({ type: "input" });
    dom.flushRaf(32);
    assert.equal(el.querySelector(".hc-lesson-caption").textContent, "At 60% (> 42%): CC breaks.");
    const svg2 = rt.renderBeatSvg(lesson.beats[0], { params: { v: 60 }, gated: {}, visible: { threshold_axis: true }, highlighted: {} }, { cardWidth: 320, quick: true }).svg;
    assert.ok(!svg2.includes('data-shape-id="ptr_lo"'));
    assert.ok(svg2.includes('data-shape-id="ptr_hi"'));
    assert.ok(svg2.includes("translate(163.20 0.00)"));
    canvas.dispose();
  });
});
