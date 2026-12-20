# Honeycomb Lens · Draw the thing students are trying to understand

Follow-up to [One drawing you can change](LENS_DIAGRAM_PLAN.md) using the [18-lesson screenshot review](../render-review/index.html). Proposed implementation sequence. The review covers WebKit replay with entrance motion disabled. Its audience ratings are hypotheses to test.

## The experience to build

Circle “a crest meets a trough.” Two equal waves appear above their sum. A handle slides one wave sideways. Ask **“Where would you put the blue crest to make the bottom line go flat?”** The reader can try immediately. At half a cycle the sum becomes a line. Keep both input waves visible so cancellation cannot be mistaken for disappearance. Offer the equation and assumptions on demand. Then ask what happens if one wave has half the amplitude.

One interaction serves both audiences. A younger reader can discover cancellation by moving a shape. An undergraduate can connect phase, amplitude and the equation, then solve a new case. No age inference or separate lesson engines. Use existing step navigation for the explanation and transfer question. Never require an answer before exploring.

## Keep the current delivery path

| Layer | Responsibility |
| --- | --- |
| Native capture and overlay | Keep authorized crop, source anchoring, placement, cancellation and existing provider selection. Use Editorial as the rollout switch. |
| [Planner](../lesson_planner.py) | Choose a representation by what the reader needs to compare, change or predict. Supply evidence, assumptions, bounded inputs and one coherent opening. |
| [Python contract](../lesson_contract.py) and [JS contract](../lesson_contract.js) | Agree on accepted records, allowed expressions, references, ranges and expansion limits. Share positive and negative fixtures. |
| [Stream](../lesson_stream.py) | Continue cumulative v2 revisions. Preserve the last valid drawing during interruption. Never show a control with an unresolved target. |
| [Runtime](../lesson_runtime.js) and [styles](../lesson.css) | Own geometry, labels, accessibility and transitions. A single local choice drives the picture, readout and explanation. |
| [Replay](../lesson_replay.html) and [evaluation](../lesson_eval.py) | Inspect rendered states and learning outcomes separately from schema validity. |

The runtime already has expandPartitions and composeFocusedBeat. The latter is used in Editorial focus. The default nodeGlyph maps basic shapes to the same small set of isometric objects. Adding icons there alone would leave the wrong relationships intact. Keep network drawings for genuine networks.

## 1 · Make the existing interactions trustworthy

**First change set — reproduce the failures.** Load the saved lesson JSON through the replay fixture injection path. Keep original captures unchanged. Add deterministic WebKit checks for default and Editorial, with a fresh page per case. Record opening, before input, after input and return to start. Check the visible SVG, text and bounding rectangles together. A changed number alone cannot pass. Separate fixture defects from runtime defects by inspecting whether the record actually declares the required alternative.

**Second change set — fix state and layout.** Reuse composeFocusedBeat to gather dependent marks across received steps. Keep reveal gates, focus, current selections and stable IDs as new revisions arrive. Prefer one diagram with its control and short caption. Move secondary prose behind the next step. Size to the verified free region and use the existing panel when the pair cannot fit. Reserve label space at limits. Check the visible viewport for clipping by navigation. Preserve keyboard operation, reduced motion and Escape.

| Regression | Required visible result |
| --- | --- |
| [Binary search](../render-review/comp-07-after.png) | Selecting 14, 2, 9, 20, 5 changes the actual row. Mark 9 as midpoint. Shade the discarded left side including 14. Explain why this violates the search guarantee. |
| [Price ceiling](../render-review/econ_price_ceiling-after.png) | Fix the authored fixture. With cap P use price min(P,80), demand (140 − price)/2 and supply max(0,(price − 20)/2). Drive guides and readouts together. At caps 0, 60, 80 and 160 expect demand/supply of 70/0, 40/20, 30/30 and 30/30. Fit the entire domain or narrow the slider explicitly. Keep the legal cap distinct from the transaction price. |
| [Dice](../render-review/math-10-after.png) | Show 4, 6 or 10 outcomes with exactly one highlighted and matching probability. |
| [Attention](../render-review/cs_grouped_query_attention_compact-first.png) | At 1, 2 and 8 KV heads retain eight attached query wires and cache fractions 1/8, 1/4 and 1. |
| [Hydrogen bond](../render-review/chemistry_hydrogen_bond-after.png) | Keep both molecules visible throughout rotation. The dashed bond and alignment message agree at both extremes. |

Use existing conditional marks and numeric choice values where possible. For a malformed generated example, fix the planner examples and validation where the inconsistency is detectable. Never rewrite a saved failure to count it as a passing generation. If alternatives are absent, present a supported static explanation. Generic validation cannot prove subject accuracy.

## 2 · Prove visual variety with three small demonstrations

Build hand-authored fixtures first. Each must teach something with the caption covered. Keep a single visual style, direct labels and one accent for the changing quantity.

| Demonstration | Implementation | Proof |
| --- | --- | --- |
| Wave interference | Extend existing plots with bounded sin and cos in radians in both expression evaluators and validators. Use a phase slider in turns and identical x scales for inputs and sum. Preserve a fixed y scale. | At 0, ¼ and ½ turns the sum amplitudes are 2, √2 and 0 for equal unit waves. Verify sampled values and visible paths. |
| Binary search | Use sequence marks and gated alternatives. Show the selected row, midpoint and discarded interval. Add a bounded range highlight only if current sequence styling cannot express it. | A reader can point to the lost target and explain why sorting matters. |
| Dramatic irony | Use the supplied scene, two labeled viewpoints and conditional text. Switch between an aside and speaking aloud. Avoid invented dialogue when the source gives only a summary. | The audience retains the information. The other characters gain it only when the line is public. |

If a capability is missing, add the smallest reusable operation. Follow the compact partition pattern for expansion into existing marks. Check what the client actually advertises and what the planner can emit end to end. A working partition fixture alone does not demonstrate planner support. Gate new expressions as well as element types. Older clients receive ordinary supported marks or a fixed explanation. No raw generated SVG, code, remote assets or additional inference per gesture.

## 3 · Get fresh generations to use the drawings

1. Teach the planner to choose by relationship. A changing function calls for a plot, ordered elimination for a sequence, differing knowledge for viewpoints, shared resources for a partition. Include a counterexample where a network would obscure the mechanism. Avoid matching subject keywords in runtime code.
2. Use the existing relationship-first experiment separately from Editorial. Require the opening to contain a complete example with legal initial values. Bind the first experiment to the same objects. Label illustrative values and assumptions. Keep the source setting recoverable.
3. Rerun the same 12 prompts with the same provider and model. Compare baseline, runtime-only replay and fresh planner output separately. Use three fresh runs per prompt to expose variation. Report failed attempts, representation chosen, visible effect, correctness, latency and token use. Keep held-out transfer prompts sealed until the design is fixed.
4. Expand only after the pilot works. For osmosis show a selective membrane and bidirectional motion with net direction under stated conditions. For catalysis draw two energy paths with common endpoints. For history show dated evidence and explicitly hypothetical trade routes. Keep the existing kinetic-energy and tangent plots as regression controls.

## 4 · Decide whether to ship

- **Replay.** Run all 18 review cases on light, dark and dense surfaces at 320 and 448 px lesson widths. Exercise every discrete option, slider boundaries and critical transitions. Test delayed and interrupted updates. Require no known contradictory states, inaccessible controls or clipped essential marks in the release fixtures.
- **Native.** Compare the signed app with Editorial off and on. Test real pointer drag, keyboard, display changes, source movement and dismissal. Retain the [existing timing targets](LENS_DIAGRAM_PLAN.md#how-we-decide-to-ship). Measure release to visible relationship and usable control separately. Count missing drawings. Confirm zero model calls on input.
- **Child appeal.** In a consented pilot with ages 8–12, show matched openings in counterbalanced order. Ask what they see before giving instructions. Record independent first actions, voluntary second experiments, preference and what they think changed. Separate excitement from comprehension.
- **College learning.** Give matched unfamiliar tasks with equivalent reading time. Collect prediction, explanation and an unseen transfer answer. Score against a prewritten answer key. For example, two waves of amplitudes 1 and ½ in opposition leave amplitude ½. Record accuracy, time and confident errors.
- **Release decision.** Keep Editorial opt-in until the new version attracts more voluntary exploration and improves transfer without increasing misconceptions or regressing timing. Report raw counts and uncertainty. A small usability pilot guides iteration and cannot establish learning efficacy. If any gate fails, disable the experiment and retain compatible v2 output.

**First demo to review** — side-by-side recordings of the same binary-search selection, the price ceiling crossing equilibrium and a wave pair cancelling. The first two demonstrate trust. The third demonstrates why a child might reach for the control. Follow with a fresh uncurated generation for each before expanding the vocabulary.
