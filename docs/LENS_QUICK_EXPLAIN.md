# Honeycomb Lens · Quick Explain

**Revised 21 December 2026 after the v2 showcase.** This is the next implementation plan for native Circle. Use the [showcase](../render-review/v2-showcase/index.html) as the baseline. The [earlier learning plan](LENS_LEARNING_PLAN.md) remains background. This revision supersedes the proposal to add artwork dispatch. It already exists.

## Product decision

Give the reader one useful picture and one sentence beside the selection. Include one control only if moving it answers a question. Leave the source visible and preserve scroll position. The reader can keep reading immediately, dismiss with Escape or request depth through the existing follow-up. Keep the full lesson experience available.

Circle **central conduit**. A small volcano cutaway highlights a continuous passage. “The conduit carries magma from the chamber toward the surface.” The reader can trace it immediately. No pressure slider, invented eruption threshold or compulsory navigation. Circle a question about pressure instead and the relevant drawing may change. A straightforward definition can stand alone when a diagram adds nothing.

**First milestone** — demonstrate the same native Circle gesture on osmosis, a volcano and a literary aside. Verify a reversible change, a recognizable structure and a comparison of viewpoints. Use the current model and existing SVG engine. Defer new models, additional primitives and a general asset library until these examples expose a concrete need.

## What we can reuse

- [Planner](../lesson_planner.py) already distinguishes artwork and image-backed illustration. [WebKit](../lesson_runtime.js) renders both, plus particles, stages, storyboards, plots and sequences. Keep the v2 contract, native capture, placement and local controls.
- The [four saved live cases](../render-review/v2-showcase/bench_summary.json) reached their first server update in 0.91–1.68 seconds. [The stream](../lesson_stream.py) measures emission. Native capture, placement and visible paint still need timing. Keep the four live cases distinct from the polished hand-authored fixtures.
- Quick Explain is an opt-in presentation and generation mode for v2 Circle. Keep it independent of Editorial styling and the legacy quick object in the overlay. Keep raster generation available outside this mode.

## Where Iris belongs

Use the [Iris repository](https://github.com/JLSteenwyk/iris) and [worked examples](https://jlsteenwyk.com/iris/) as authoring and review guidance. The following are proposed Honeycomb adaptations. No skill installation or separate inference call per selection. Pin an upstream revision and retain its MIT notice if incorporating code or instructions. Check example data rights independently.

| Iris guide | When to use it | Concrete Honeycomb output |
| --- | --- | --- |
| [infographic](https://github.com/JLSteenwyk/iris/blob/main/skills/infographic/SKILL.md) | Designing the planner | One question, one likely misconception and one observable relationship per example. Keep the answer short. For “conduit,” distinguish the passage from the chamber. |
| [illustrate-science](https://github.com/JLSteenwyk/iris/blob/main/skills/illustrate-science/SKILL.md) | Authoring reusable drawings | Pick the view that exposes the mechanism. Draw the outer contour, junctions and diagnostic detail. Return landmark coordinates with the shapes. Use them for leaders, hit targets and motion. |
| [compose-figure](https://github.com/JLSteenwyk/iris/blob/main/skills/compose-figure/SKILL.md) | Implementing layout | Reserve caption, labels and touch space first. At narrow widths remove texture and secondary labels before shrinking the feature the student needs. |
| [colorblind-friendly](https://github.com/JLSteenwyk/iris/blob/main/skills/colorblind-friendly/SKILL.md) | Styling and reviewing screenshots | Pair hue with shape, line pattern or a direct label. Trace the same route in gray and simulated protan, deutan and tritan views, on actual page backgrounds. |
| [verify-evidence](https://github.com/JLSteenwyk/iris/blob/main/skills/verify-evidence/SKILL.md) | Writing expected answers | Derive facts independently of rendering code. Check the actual visible result. For a lever, calculate torques from the input forces and distances, then inspect which way it tips. |
| [stress-test-figure](https://github.com/JLSteenwyk/iris/blob/main/skills/stress-test-figure/SKILL.md) | Regression testing | Change one condition per test. Reverse concentrations, equalize forces, remove a required anchor, use long labels, interrupt the stream. Record expected failures and safe fallbacks. |
| [prototype-figure](https://github.com/JLSteenwyk/iris/blob/main/skills/prototype-figure/SKILL.md) | Before changing the default | Compare two genuinely different compositions of the same evidence against a question set in advance. |
| [review-figure](https://github.com/JLSteenwyk/iris/blob/main/skills/review-figure/SKILL.md) | Reviewing each candidate | Record what the screenshot suggests before reading the caption. Identify the likely misunderstanding, its cause, the smallest repair and a retest. |
| [learn-figure-style](https://github.com/JLSteenwyk/iris/blob/main/skills/learn-figure-style/SKILL.md) | After a design wins | Preserve the winning convention in the smallest relevant renderer or CSS rule with a reference screenshot and test. Keep inferred preferences provisional. |

Only a short instruction needs to survive into model context. **Identify the confusing relationship. Choose a view that makes it visible. State it in one sentence. Add a control only when changing it teaches something. Preserve the distinction between source claims and schematic examples.** Implement everything else in examples, local code and tests.

## Implementation sequence

### 1 · Freeze the evidence and repair the first misleading interaction

Use **review-figure**, **verify-evidence** and **stress-test-figure**. Preserve the [live osmosis output](../render-review/v2-showcase/live_osmosis.json) unchanged. Turn it into a failing regression using [visual intelligence tests](../tests/canvas/lesson_visual_intelligence.test.mjs) and [WebKit replay](../tests/canvas/replay/replay_checks.py).

The first beat fixes solute counts at 2 and 10, flux at 6 and the side labels at low and high. Only the readout depends on S, through max(S − 2, 0). The runtime exchanges pairs of water particles. Those swaps illustrate motion in both directions but cannot establish a net rate.

For this schematic assume identical compartment volumes, equal pressure, the same impermeant solute and a membrane permeable to water. Derive right-hand count, direction and accessible text from one state. Use neutral side labels or update them. Show direction qualitatively. Keep ordinary molecular motion distinct from the directional cue. Never report particle-count difference as measured flow.

| Right solute count | Expected result with 2 on the left |
| --- | --- |
| 10 | Ten solute marks on the right. Net arrow right. |
| 2 | Two on both sides. No net arrow. Water can still cross both ways. |
| 0 | None on the right. Net arrow left. |
| 10 again | Original counts, direction and explanation return. |

Check the actual visible SVG, control, spoken description and caption at each state. In the planner, reject a purported drawing control that only alters readouts. Verify subject-specific direction in independent examples. When dependencies are missing, show the supported static relationship without the misleading control. Apply this to fresh output as well as fixtures.

### 2 · Prototype the smallest useful native view

Use **infographic**, **prototype-figure** and **compose-figure**. Freeze the source, answer, geometry and model output. Compare existing v2 with two layouts in replay, then take the best candidate into the native app.

- **Picture first.** One highlighted feature with a direct label, then one sentence below.
- **Explanation first.** A sentence anchored to the selected phrase, then a drawing with the corresponding feature emphasized. Use the same facts and control as the first candidate.

Choose by a predetermined task. Can someone trace the conduit, predict flow after reversal, or say who heard the aside? Review the full desktop at reading size before examining isolated crops. Hide the explanatory sentence for the first visual read, then restore it and check the combined meaning. Allow a different choice for a comparison than for a cutaway.

In [lesson_runtime.js](../lesson_runtime.js) and [lesson.css](../lesson.css), omit redundant titles, tier tabs, prediction prompts, badges, step navigation and repeated controls in the compact view. Keep essential assumptions, labels, attribution, accessible descriptions and focus indicators. Preserve the source, avoid overlap and fall back to the existing panel in a crowded margin. Keep the active drawing stable when later records arrive.

### 3 · Refine the pictures with Iris

Use **illustrate-science**, **colorblind-friendly** and **learn-figure-style**. Work on existing renderers first. Do not add ornamental detail until the relationship survives at the smallest size.

| Case and evidence | Visual change | Pass condition |
| --- | --- | --- |
| [Volcano](../render-review/v2-showcase/live_volcano.png) | Separate the outer silhouette, chamber and vent. Use a single shared path for the passage and its highlight. Move competing pins away from the crater. | A reader traces chamber to crater at 320 px. Resizing keeps leaders attached. |
| [Osmosis](../render-review/v2-showcase/live_osmosis.png) | Distinguish solute and water by shape as well as color. Place the net arrow at the membrane. | The three states in step 1 remain legible in grayscale and reduced motion. |
| [Aside](../render-review/v2-showcase/live_globe.png) | Label the audience and the other character directly. Show the same line from both viewpoints. | A reader identifies who heard it without decoding “known” and “hidden” badges. Avoid invented quotes. |
| [Waves](../render-review/v2-showcase/live_wave.png) | Use consistent axes, differentiated line styles and a prominent sum. | Equal opposing inputs stay visible when their sum is flat. |

Record accepted rules in local design tokens or geometry helpers. Test 320 and 448 px on light, dark and busy pages, keyboard, reduced motion, grayscale and simulated color-vision differences. Save a screenshot and specific reader task for every rule. Separate calculated values, source facts and schematic details. Do not learn decorative features from a single screenshot.

### 4 · Generate less, preserve the full lesson on demand

Carry the mode through [overlay](../overlay.html), [server](../server.py), [planner](../lesson_planner.py) and [stream](../lesson_stream.py). Negotiate support before enabling. Keep the current path unchanged with the flag off.

1. Use approved selection context and existing OCR. Include the authorized selected crop when spatial evidence matters. Request one complete beat with evidence, a useful visual when warranted and no more than one bound interaction. Prefer existing compact representations. Keep complex geometry local when reusable. Never force a drawing into a short token budget at the expense of accuracy.
2. Accept a final single beat without waiting for additional tiers. Preserve the last valid answer on interruption and reject stale updates. If a picture cannot be supported, retain a concise grounded answer. Count missed visuals separately.
3. Exclude image-backed elements from the quick prompt and enforce the exclusion before server image dispatch, including streamed prefixes. Retain the illustration evidence label. Confirm zero image jobs, zero inference on manipulation and at most one planner request per uncached quick selection.
4. Preserve the question and local choices for optional depth. Never auto-expand. Test reopening, follow-up, dismissal, keyboard focus, click-through and switching back to full lessons.

### 5 · Decide whether it helps readers

First compare existing v2 and Quick Explain using the same model. Replay identical inputs to isolate design effects. Then use fresh generations, including an unseen example per mechanism, and report failures. Include lever and binary-search cases from the [earlier plan](LENS_LEARNING_PLAN.md). Only compare providers once prompt and presentation are stable.

- **Native measurement.** Correlate selection release, capture, request, first server update, first complete relationship visible, operable control where applicable and completion. Measure elapsed time within each clock domain. Validate the paint estimate against screen recordings of approved examples. Keep private source content out of logs.
- **Proposed engineering targets.** Median release to meaningful picture under 800 ms and to complete quick answer under 1.5 s. Track p95, cold and warm cases, fallback frequency, billed tokens and cost per correct usable answer. Treat 150–350 output tokens as a hypothesis for routine cases. Count missing answers and failed drawings. Remove unconditional timing promises from planner examples.
- **Reader pilot.** Counterbalance matched passages across current and quick experiences. Ask for the mechanism or a prediction, then check comprehension of the next sentence. Measure correct answers, time back to reading, repeated requests and misconceptions. For younger readers with appropriate consent, ask what drew their attention and whether they want to explore again. Report raw counts. Neither screenshots nor a quick dismissal prove learning.
- **Release decision.** Require all controlled correctness and accessibility regressions to pass. Keep the mode opt-in if pilot accuracy declines, misconceptions increase or readers take longer to resume. Investigate larger samples before claiming benefit. Retain the switch back to full v2.

## Review packet for the first milestone

Deliver paired full-screen native captures and short recordings, the unchanged input and resulting record for each approved example, a timing trace, a reader task and an Iris review note. Each note identifies the visible issue, likely mistaken inference, smallest proposed change and retest result. Keep hand-authored, replayed and freshly generated evidence visibly separated. No new rendering stack is required to start.
