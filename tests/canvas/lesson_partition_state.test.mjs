/* Partition control state and label tests.
 *
 * Hypothesis K: a declarative partition control must open on the documented
 * `groups.start` value (not merely on its first authored choice), keep the
 * authored option order, and label its options/prompt from the authored
 * itemLabel/groupLabel without topic-specific pluralization hacks.
 */

import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const root = path.resolve(__dirname, "..", "..");
const require = createRequire(import.meta.url);
const rt = require(path.join(root, "lesson_runtime.js"));

const SOURCE_IDS = ["s1"];
const OPTS = { sourceIds: SOURCE_IDS, verifiedCrop: true };

function partitionLesson(opts) {
  const {
    items,
    choices,
    start,
    param = "g",
    itemLabel = "Q",
    groupLabel = "KV",
    prompt,
    caption = "Items split evenly across groups.",
    id = "pt",
  } = opts;
  const element = {
    t: "partition",
    id,
    items,
    itemLabel,
    groupLabel,
    groups: { param, start, choices },
    readouts: [{ label: "per group", expr: items + " / " + param }],
  };
  if (prompt !== undefined) element.prompt = prompt;
  return {
    v: 2,
    subject: "Partition test",
    depth: "relationship",
    anchor: "s1",
    beats: [
      {
        id: "b1",
        caption,
        basis: "source",
        sources: ["s1"],
        elements: [element],
      },
    ],
    claims: [{ beat: "b1", text: caption, basis: "source", sources: ["s1"] }],
  };
}

function envelope(lesson, rev = 1, final = true) {
  return { v: 2, request_id: "r1", lesson_id: "l1", rev, phase: "complete", final, lesson };
}

function mount(lesson) {
  const state = rt.createLessonState();
  const res = rt.applyLessonUpdate(state, envelope(lesson), OPTS);
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []).slice(0, 300));
  return { state, ls: state.lessons.l1 };
}

function render(beat, ls) {
  const view = rt.computeView(ls);
  return rt.renderBeatSvg(beat, view, { editorial: true, cardWidth: 400 }).svg;
}

function count(svg, re) {
  return (svg.match(re) || []).length;
}

function texts(svg) {
  return [...svg.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]);
}

test("brief-b-18 shape: choices [1,2,4,8] with start 2 opens on 2 groups and four per group", () => {
  const caption = "Eight query heads split evenly across two KV heads, so each KV head serves four query heads.";
  const lesson = partitionLesson({
    items: 8,
    choices: [1, 2, 4, 8],
    start: 2,
    itemLabel: "query heads",
    groupLabel: "KV heads",
    caption,
  });
  const { ls } = mount(lesson);
  const beat = ls.lesson.beats[0];
  const inter = beat.interaction;
  assert.equal(inter.kind, "value");
  assert.equal(inter.param, "g");
  // Authored option order is preserved; start is carried separately.
  assert.deepEqual(inter.options.map((o) => o.value), [1, 2, 4, 8]);
  assert.equal(inter.start, 2);

  // Opening state equals the documented start, in state and in the view.
  assert.equal(ls.params.g, 2);
  const view = rt.computeView(ls);
  assert.equal(view.params.g, 2);
  assert.deepEqual(view.readouts[inter.id], [{ label: "per group", value: "4" }]);

  const svg = render(beat, ls);
  assert.equal(count(svg, /class="hc-wire"/g), 8, "eight wires at opening");
  assert.equal(count(svg, /data-node="pt:g/g), 2, "two group nodes visible at opening");
  assert.equal(count(svg, /data-node="pt:i/g), 8, "eight item nodes visible at opening");
  assert.ok(svg.includes("KV head 1") && svg.includes("KV head 2"), "two groups labeled individually");
  assert.ok(svg.includes("query head 1") && svg.includes("query head 8"), "items numbered with a space");
  // No naive pluralization artifacts and no duplicated topic word.
  assert.ok(!/headss/i.test(svg), "no headss");
  assert.ok(!/heads heads/i.test(svg), "no duplicated noun");
  assert.ok(!/query heads\d/i.test(svg), "item labels are not concatenated onto a plural");
  assert.ok(!svg.includes("KV heads1"), "group labels are not concatenated onto a plural");

  // Labels and default prompt are derived generically from the authored labels.
  assert.deepEqual(inter.options.map((o) => o.label), [
    "1 KV head",
    "2 KV heads",
    "4 KV heads",
    "8 KV heads",
  ]);
  assert.equal(inter.prompt, "Change the number of KV heads.");

  // The caption is present at opening (SVG title/aria-label carry it).
  assert.ok(svg.includes(caption.slice(0, 60)), "caption is rendered at opening");
  assert.equal(beat.caption, caption);
});

test("every documented start (1,2,4,8,12) opens on that value and regroups on every choice", () => {
  const cases = [
    { items: 1, choices: [1], start: 1 },
    { items: 2, choices: [1, 2], start: 2 },
    { items: 4, choices: [1, 2, 4], start: 4 },
    { items: 8, choices: [1, 2, 4, 8], start: 4 },
    { items: 12, choices: [1, 2, 3, 4, 6, 12], start: 6 },
  ];
  for (const c of cases) {
    const { state, ls } = mount(partitionLesson({ ...c, param: "g", itemLabel: "J", groupLabel: "W" }));
    const beat = ls.lesson.beats[0];
    const inter = beat.interaction;
    assert.deepEqual(inter.options.map((o) => o.value), c.choices, "option order preserved for items=" + c.items);
    assert.equal(ls.params.g, c.start, "opens on start for items=" + c.items);
    let view = rt.computeView(ls);
    assert.equal(view.readouts[inter.id][0].value, String(c.items / c.start), "readout at start for items=" + c.items);
    let svg = render(beat, ls);
    assert.equal(count(svg, /class="hc-wire"/g), c.items, "all items wired at start for items=" + c.items);
    assert.equal(count(svg, /data-node="pt:g/g), c.start, "start group row for items=" + c.items);

    // Every choice — including the first and last — is reachable and wires
    // each item exactly once into the selected number of groups.
    for (const k of c.choices) {
      rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: inter.id, param: "g", value: k });
      view = rt.computeView(ls);
      assert.equal(ls.params.g, k);
      assert.equal(view.readouts[inter.id][0].value, String(c.items / k), "readout at " + k + " for items=" + c.items);
      svg = render(beat, ls);
      assert.equal(count(svg, /class="hc-wire"/g), c.items, "wires at " + k + " for items=" + c.items);
      assert.equal(count(svg, /data-node="pt:g/g), k, "groups at " + k + " for items=" + c.items);
      assert.equal(count(svg, /data-node="pt:i/g), c.items, "items stay visible at " + k);
    }
  }
});

test("labels inflect generically from authored text without topic-specific assumptions", () => {
  const cases = [
    { groupLabel: "KV", choices: [1, 2, 8], labels: ["1 KV", "2 KVs", "8 KVs"], prompt: "Change the number of KVs." },
    { groupLabel: "KV heads", choices: [1, 2], labels: ["1 KV head", "2 KV heads"], prompt: "Change the number of KV heads." },
    { groupLabel: "worker", choices: [1, 3], labels: ["1 worker", "3 workers"], prompt: "Change the number of workers." },
    { groupLabel: "glass", choices: [1, 2], labels: ["1 glass", "2 glasses"], prompt: "Change the number of glasses." },
    { groupLabel: "query", choices: [1, 4], labels: ["1 query", "4 queries"], prompt: "Change the number of queries." },
    { groupLabel: "buses", choices: [1, 2], labels: ["1 bus", "2 buses"], prompt: "Change the number of buses." },
  ];
  for (const c of cases) {
    const items = c.choices[c.choices.length - 1];
    const choices = c.choices.filter((k) => items % k === 0);
    const { ls } = mount(partitionLesson({ items, choices, start: 1, groupLabel: c.groupLabel, itemLabel: "item" }));
    const inter = ls.lesson.beats[0].interaction;
    const expected = c.labels.filter((_, i) => choices.includes(c.choices[i]));
    assert.deepEqual(inter.options.map((o) => o.label), expected, "labels for " + c.groupLabel);
    assert.equal(inter.prompt, c.prompt, "default prompt for " + c.groupLabel);
    for (const label of inter.options.map((o) => o.label)) {
      assert.ok(!/\b(\w+) \1\b/i.test(label), "no repeated word in " + label);
    }
  }
});

test("user selection keeps option order, updates wires/readouts, and returns to the opening drawing", () => {
  const { state, ls } = mount(
    partitionLesson({
      items: 8,
      choices: [1, 2, 4, 8],
      start: 2,
      itemLabel: "query heads",
      groupLabel: "KV heads",
    })
  );
  const beat = ls.lesson.beats[0];
  const inter = beat.interaction;
  const opening = render(beat, ls);

  // User selection path (the same reducer action a keyboard-activated radio
  // button or click dispatches).
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: inter.id, param: "g", value: 8 });
  assert.equal(ls.params.g, 8);
  assert.equal(ls.interactions[inter.id].value, 8);
  assert.equal(rt.computeView(ls).readouts[inter.id][0].value, "1");
  let svg = render(beat, ls);
  assert.equal(count(svg, /data-node="pt:g/g), 8);
  assert.equal(count(svg, /class="hc-wire"/g), 8);

  // The programmatic Drawing interface (used by the native keyboard/host
  // driver) changes the same control and snaps to an authored option.
  const drawing = rt.createDrawing(state, OPTS);
  const focused = drawing.change(inter.id, 4);
  assert.ok(focused, "focus returns for the control's beat");
  assert.equal(ls.params.g, 4);
  assert.equal(rt.computeView(ls).readouts[inter.id][0].value, "2");
  assert.deepEqual(inter.options.map((o) => o.value), [1, 2, 4, 8], "order never mutates");

  // Selecting back to the start reproduces the opening drawing exactly.
  drawing.change(inter.id, 2);
  assert.equal(ls.params.g, 2);
  assert.equal(render(beat, ls), opening, "returning to start restores the opening drawing");
});

test("later revisions preserve a learner's selection; same-revision replacement is rejected as stale", () => {
  const lesson = partitionLesson({
    items: 8,
    choices: [1, 2, 4, 8],
    start: 2,
    caption: "Opening caption.",
  });
  const { state, ls } = mount(lesson);
  const inter = ls.lesson.beats[0].interaction;
  rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: inter.id, param: "g", value: 4 });
  assert.equal(ls.params.g, 4);

  // Same-revision replacement is not supported: rejected as stale, state kept.
  const same = rt.applyLessonUpdate(
    state,
    envelope(partitionLesson({ items: 8, choices: [1, 2, 4, 8], start: 2, caption: "Replacement caption." }), 1),
    OPTS
  );
  assert.equal(same.accepted, false);
  assert.equal(same.reason, "stale");
  assert.equal(ls.params.g, 4, "stale update leaves the learner's choice alone");
  assert.equal(ls.lesson.beats[0].caption, "Opening caption.");

  // Later revision: existing selection is preserved; a newly declared
  // partition param seeds at its own start.
  const revised = partitionLesson({
    items: 8,
    choices: [1, 2, 4, 8],
    start: 2,
    caption: "Revised caption.",
  });
  revised.beats.push({
    id: "b2",
    caption: "Twelve items split across three or four teams.",
    basis: "source",
    sources: ["s1"],
    elements: [
      {
        t: "partition",
        id: "pt2",
        items: 12,
        itemLabel: "item",
        groupLabel: "team",
        groups: { param: "teams", start: 3, choices: [4, 3] },
      },
    ],
  });
  const res = rt.applyLessonUpdate(state, envelope(revised, 2), OPTS);
  assert.equal(res.accepted, true, JSON.stringify(res.errors || []).slice(0, 300));
  assert.equal(ls.params.g, 4, "existing learner selection survives a later revision");
  assert.equal(ls.params.teams, 3, "new partition param opens on its declared start, not choices[0]");
  assert.deepEqual(ls.lesson.beats[1].interaction.options.map((o) => o.value), [4, 3], "authored order kept");
  assert.equal(ls.lesson.beats[0].caption, "Revised caption.");
});

test("narrow quick grouping keeps every wire between the same two rows", () => {
  const lesson = partitionLesson({ items: 8, choices: [1, 2, 4, 8], start: 2, itemLabel: "query heads", groupLabel: "KV heads" });
  const state = rt.createLessonState();
  const accepted = rt.applyLessonUpdate(state, envelope(lesson), { ...OPTS, quick: true });
  assert.equal(accepted.accepted, true);
  const ls = state.lessons.l1;
  const beat = ls.lesson.beats[0];
  for (const value of [2, 1, 4, 8, 2]) {
    rt.reduceLessonEvent(state, { type: "param", lessonId: "l1", interactionId: "pt:ctrl", param: "g", value });
    const {svg} = rt.renderBeatSvg(beat, rt.computeView(ls), { quick: true, cardWidth: 290 });
    assert.equal(count(svg, /class="hc-wire"/g), 8);
    assert.equal(count(svg, /data-node="pt:g/g), value);
    const rows = new Set([...svg.matchAll(/data-node="[^"]+"[^>]+transform="translate\([\d.]+ ([\d.]+)\)"/g)].map(m => m[1]));
    assert.equal(rows.size, 2);
    assert.ok(svg.includes("8 query heads"));
    assert.ok(svg.includes(value + (value === 1 ? " KV head" : " KV heads")));
  }
});
