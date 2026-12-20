# Honeycomb Lens · One drawing you can change

**Proposed next phase for Editorial** · [Try the three interaction studies](diagram-study.html) · [Previous plan](LENS_GENERATIVE_DIAGRAMS.md)

Circle “eight query heads share two key/value heads.” The eight queries appear where you can still read the sentence. Their lines converge on two stacks. Change **2 → 8 → 1**. The queries stay put, the lines regroup, and the cache grows from a quarter to full size, then shrinks to an eighth. You can answer *what got smaller?* before reading the rest of the explanation.

That is the first release test. **The thing you touch and the thing it changes must stay in sight together.** Each step can change the emphasis, annotation or experiment on this drawing. A reader who never presses Next should still learn something. The linked studies are hand-authored examples of that behavior. They exercise local interaction only.

## What the previous work tells us

The 19 December timing run saved 60 Nexus Auto lessons across six subjects. The counts below use the final lesson JSON. This sample predates the last Editorial prompt changes, so repeat the measurement on the current build before judging a redesign.

- **51 of 60** openings contained both nodes and links. Nine contained a plot. No lesson used a path. The renderer has nine element kinds, yet even all ten literature openings used nodes and links. Adding a shape to the schema alone gives us little reason to expect the model to choose it.
- **55 of 60** lessons declared an interaction somewhere. Only **6 of 60** declared one in the opening step. This counts authored experiments, excluding built-in node tracing.
- The median time from HTTP request to the first update with any element was **1.15 s**. The median additional wait to the final update was **262 ms** across paired runs. The two prior native observations were about **1.2 s and 1.6 s** to a drawing. Neither measures the distribution of time to understanding. Keep Auto as the control.

WebKit replay with Editorial enabled reveals a separate problem. [Focus hides all other steps](../lesson_runtime.js#L2349). In the [attention example](../fixtures/canvas/lesson/flagship/cs_grouped_query_attention.json) step 2 owns the control, while steps 3–5 own the wires. Switching 2 → 8 updates the readout and leaves zero wires in step 2. In [economics](../fixtures/canvas/lesson/flagship/econ_price_ceiling.json), step 4 controls a plot in step 2. The existing [test](../tests/canvas/lesson_runtime.test.mjs#L288) checks the math across the lesson. It can pass with the graph out of sight.

## Build in this order

### 1 · Put the effect under the reader’s hand

Start with a failing test in [lesson replay](../lesson_replay.html). Enable Editorial in the replay adapter, activate **Try it**, change the value, and inspect the visible SVG and control bounds. Run delayed, interrupted and out-of-order streams as well as complete fixtures.

Keep `canvas.accept(update)` and the existing v2 stream. Inside [lesson_runtime.js](../lesson_runtime.js#L423), derive one drawing for the focused step. Combine its own marks with referenced objects, the marks that depend on its control, and their anchors. Search **all received steps** because attention’s links arrive later. Preserve reveal gates and original step/element keys for anonymous conditional links. Keep unrelated explanations and future answers hidden. If a control has no visible effect yet, expose it with its target when both are ready.

Keep the same drawing mounted when the reader moves between steps. Retain **All steps** for review. If a narrow margin cannot fit the control and effect together, collapse secondary prose first, then use the existing panel or visible open action. Preserve the page, source highlight, click-through, Escape and keyboard focus.

**Pass** when a single view shows eight attached wires at every supported setting. At a $60 ceiling the plot shows 40 wanted, 20 supplied and a 20-unit gap. At $80 the gap closes. Above $80 the market still clears at $80. No navigation or network request is needed to see the result. Test the old fixtures unchanged first.

Then promote the first complete relationship and its experiment to the opening view. As the rest arrives, add the handle directly to the diagram without moving the drawing or advancing the reader. Let **Try it** focus that handle. Show the next explanation on demand. Once the reader touches anything, hold their view steady through completion.

### 2 · Make the first useful drawing arrive sooner

Instrument before changing the prompt. Correlate capture and API request IDs in [overlay.html](../overlay.html#L5652). Record monotonic durations for capture, crop OCR, placement, dispatch, first model content, first validated relationship, visible drawing, enabled control and completion. Keep page content out of timing logs. Check paint estimates against screen recordings. Server emission and a JavaScript callback can both precede visible ink.

Run three experiments independently so the recordings tell us what helped.

1. **Overlap local work.** Keep the existing underline on release. In [HoneycombLens.swift](../macos/HoneycombLens.swift#L1741), prepare the authorized crop and compute surrounding free space concurrently. Start the request when the crop is ready. Match late geometry by source, display and capture generation. Surrounding pixels and text stay local. Use verified placement only.
2. **Remove startup waits.** Compare cold requests with warming one connection on the [actual lesson client](../server.py#L495) when Circle mode opens. Skip offline mode. No speculative capture or generation. If first content already exceeds the budget, report that limit separately and test routing or prompt-prefix reuse before tuning drawing speed further.
3. **Send a complete relationship first.** In [lesson_planner.py](../lesson_planner.py#L279), test a short first record against today’s header plus beat. Move topics, extra prose and optional details later. Include the evidence, one visual relationship and every required parameter with its legal initial value. If the interaction is expensive to describe, start with a correct fixed relationship and bind the control to those same objects in the next validated update. A heading, lone box or guessed drawing earns no credit.

Keep one model stream. [Python](../lesson_stream.py#L86) validates and emits cumulative snapshots. Reject stale revisions, retain the last valid drawing on interruption and preserve edits during refinement. A late update cannot take the handle out of someone’s hand. If generation stalls, keep the selection visible and cancellable. Never invent intermediate content to fill time.

**If the model is still too slow**, test exact local work separately. For a confidently recognized equation such as `2x + 3 = 11`, the [existing parser](../lesson_planner.py#L190) can identify the terms. Show the same subtraction on both sides only after a local check. Retain those terms when the explanation arrives. Skip ambiguous OCR. Report how often this applies and keep the general-case timing separate.

### 3 · Give the model a richer visual vocabulary

Have the model describe what changes and what stays fixed. WebKit owns layout, geometry, typography and hit targets. The planner should be able to express a whole relationship in one short record. This **proposed model output** replaces a list of every wire in every configuration.

```json
{"id":"a","basis":"source","sources":["o2"],"caption":"Eight queries share two sets of keys and values.","partition":{"items":8,"itemLabel":"Q","groupLabel":"KV","groups":{"param":"k","start":2,"choices":[2,8,1]}}}
```

The source states the initial setting. Label alternatives as experiments. Add the storage comparison only with support for its assumptions. With head width, precision, layers and sequence length fixed, the cache fraction is `k / 8`. During interaction, distinguish the source setting from the current one.

| Relationship | What the reader can do | Proof that it generalizes |
| --- | --- | --- |
| Group and share | Change the number of KV heads while queries hold position | Assign 12 jobs evenly to 3 or 4 workers |
| Move a threshold | Drag the ceiling itself along the price axis and close the shortage gap | Move a budget line across a cost curve |
| Attach parts in space | Move a lever’s pivot and see both arm lengths and required force change | Rotate a schematic molecule while a dashed guide stays attached to named atoms |
| Compare actual words | Scrub a passage and see where the audience knows more than a character | Use a new passage with different wording, citing only the supplied lines |

Start with grouping and the draggable guide. Replace the prompt’s default recommendation of two to four nodes with a question. Which visual property carries the idea? Sharing changes connections, a shortage changes a distance, and a turning force depends on a pivot. Test the same instructions on unfamiliar topics. Score whether the chosen drawing makes the answer visible. A quota for shape variety would reward decoration.

For irregular illustrations, add a **shared coordinate space** with grouped paths, pivots, named attachment points and measured labels. Today [each path is centered on its own row](../lesson_runtime.js#L1347). Let a connector follow its attachment as a group rotates. Mark simplifications explicitly. Use a grounded static sketch or linked quotation when manipulation would imply an unsupported claim.

Compile both concise instructions and custom geometry into the same drawing. Validate IDs, ranges, divisibility for equal groups, expression limits, finite coordinates and a maximum expanded mark count. Use shared fixtures for [Python](../lesson_contract.py) and [JavaScript](../lesson_contract.js). Negotiate new capabilities before emitting new kinds. Keep v2 working on older clients. No topic switches, raw model SVG, executable code or external assets.

### 4 · Make every change feel immediate

Use a small internal interface. Keep transport and layout decisions out of the overlay.

```ts
const view = drawing.focus(stepId)       // stable marks, controls and evidence
drawing.change(controlId, nextValue)     // update only dependent marks and readouts
drawing.accept(validatedRevision)        // merge around the reader’s local choices

type Drawing = {
  focus(step: StepId): FocusedView
  change(control: ControlId, value: number | string): void
  accept(revision: ValidatedRevision): void
}
```

[Today’s paint loop](../lesson_runtime.js#L1939) visits every step and [replaces changed SVG](../lesson_runtime.js#L2106). Keep stable SVG objects by ID, index dependencies once per revision, and patch the affected coordinates, paths and text at most once per frame. Reuse measured labels and reserve room for changing numbers. Recompute placement for genuine size, obstacle or surface changes. A fixed-size drag should do zero placement solves, dock rebuilds or hidden-step renders.

Keep the first relationship legible immediately. Leave context in quiet ink. Use placement, line style and a single accent to show the active change. Put quantities beside the marks they describe. During a drag follow the pointer directly. For discrete regrouping, try a 150 ms transition that can reverse mid-flight. Reduced motion goes straight to the end state. Provide keyboard and range alternatives.

## How we decide to ship

These are proposed gates. Start the clock at pointer release or Return. Report cold, warm and repeated requests separately. Count missing visuals and failed controls as failures, including cases that reach only a pin.

| Reader experience | Gate for the pilot |
| --- | --- |
| Selection acknowledged | Under 50 ms p95 |
| First visible relationship a reader can explain | Under 900 ms median, report p95 and success rate |
| First meaningful control visible and operable on its drawing | Under 1.5 s median on interactive tasks |
| Drag or key press | Visible change on the next display frame for at least 95% of sampled updates |
| Complete and settled | Under 3 s median and 5 s p95, with no lost edits or focus |

1. **Offline.** Replay all five flagships and five transfer cases at 320–448 px, on light, dark and dense pages. Validate every prefix. Economics and chemistry currently give `UNKNOWN_PARAM` on steps 2–3 until step 4 declares the input. Check actual visible connections, captions, labels and readouts at limits and during interruption. Replace [the any-element preview score](../lesson_eval.py#L193) with per-task relationship checks plus human review.
2. **Native.** Compare old and new on matched fresh selections, including the second display, a moved source, changing margins, physical drag and Escape. Use the existing provider guard. Record prompt size, time to first content, total tokens and failed attempts alongside timings. Keep held-out cases untouched until the design is frozen.
3. **Learning.** Randomize the old and new experiences across matched tasks. Pause on the opening drawing and ask what changes. Then give an unseen example, such as three KV heads for twelve queries. Ask how many queries share each head and what fraction of the full cache remains. The answers are four and one quarter. Advance when readers make correct predictions faster without losing accuracy.

**Decision.** Build the focused drawing and timing probes first, behind an Editorial experiment switch. A board that accumulates every step would crowd the margin. Streaming every individual mark can expose half a relationship. Use the smallest complete idea as the unit of delivery and keep the reader’s objects stable. The first milestone is a recorded attention and price-ceiling comparison on the signed app, with the existing Editorial renderer one switch away.
