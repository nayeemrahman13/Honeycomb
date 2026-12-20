# Honeycomb Lens · Generative diagrams

**Architecture proposal for review · 18 December 2026 · implementation started 19 December 2026**

> **Implementation status (19 Dec 2026).** The engine described below is implemented
> and offline-verified; the plan gates now track what is done vs. deferred to the
> live (non-dev) evaluation thread. Rollout switch: `HONEYCOMB_CANVAS_V2=1`
> (or `--canvas-v2` on `launch_lens.sh`), negotiated per request with
> `canvas_v: 2` on the same guarded `/api/explain-region` / `/api/explain-screen` (legacy aliases `/api/swarm-region` / `/api/swarm-screen`)
> routes. Canvas v1 is untouched and remains the rollback path.
>
> Modules: `lesson_contract.py` / `lesson_contract.js` (v2 schema, expression
> DSL, validation — mirrored rules), `lesson_planner.py` (context, teaching
> prompt, NDJSON beat streaming, offline local lessons), `swarm_engine.py`
> (`stream_lesson_canvas`), `lesson_runtime.js` + `lesson.css` (the WebKit
> renderer: composes elements into SVG, progressive beats, local interactions),
> `lesson_eval.py` (Phase 3/4 harnesses), fixtures in `fixtures/canvas/lesson/`.

## The experience we want

**Circle the thing you’re stuck on. A tutor starts drawing right there.**

Borrow the rhythm of a familiar blackboard lesson. Start with something the learner recognizes, draw one connection, then change one thing so they can see why it matters. The surprise comes from how closely the drawing fits the question and the page. No setup, subject selector, presentation mode or compulsory quiz.

### First minute · a paper about Transformers

1. **Point.** Circle “Transformer” with an empty question. The loop settles into a fine underline. When OCR is confident, the exact words light up. If two readings are genuinely tied, offer the two phrases in place. Never ask the learner to retype a clear selection.
2. **Draw the first idea.** In the whitespace below the abstract, write “The animal was tired because it ran.” Draw an arc from *it* to *animal*. Beside the arc, “A Transformer uses attention to draw on other words when figuring out what a word means here.” Mark the sentence as an example. The arc illustrates one relationship, not a measured attention weight.
3. **Build on it.** Without another click, zoom out conceptually. Keep the sentence in place and connect it to a small sketch of the paper’s translation model. The encoder builds context for the input. The decoder uses that context and what it has already written to predict the next token. Trace one cross-attention link back to the source. A compact layout can stack these beats.
4. **Let the learner steer.** Offer one invitation attached to the drawing, “Try changing *animal* to *animals*.” Change the example to “The animals were tired because they ran.” Move the arc with the words. Explain that the pronoun changes with its referent. This illustrates a language pattern. A model prediction would require a separate experiment.
5. **Go deeper or leave.** “Show the math” unfolds one attention head in place. “Simpler” returns to the sentence. A follow-up keeps the learner’s edits. Escape dismisses the lesson and returns clicks to the paper. A desktop switch clears the old lesson.

### What gives it that familiar feel

- Use the learner’s own words, numbers and notation. Write in short, conversational sentences. Reveal a mark when the sentence refers to it. Keep previous work visible so the learner can retrace a step.
- Use a steady ink color for the source, one accent for the current idea and a distinct line style for a proposed change. Use hand-drawn strokes for emphasis and crisp typeset equations, axes and labels for precision. Match the page contrast.
- Draw directly in nearby whitespace when legible. Otherwise use a small writing surface anchored beside the selection. Never cover the evidence. Collapse to the dock when there is no safe placement. Avoid toolbars, decorative effects and forced playback. Let a click finish the reveal instantly.
- Start silently. Captions carry the entire lesson. Test optional synchronized narration later. Respect reduced motion, keyboard access and a static final view.
- Use document and question cues to choose a starting depth. Never assume expertise from the paper alone. Offer a way to change depth without starting over. Keep preferences session-local for the prototype.

## Five demonstrations of one engine

| Learner and selection | First useful drawing | What the learner can try | Evidence of understanding |
|---|---|---|---|
| Chemistry · hydrogen bonding | Two water molecules with partial charges, solid O–H bonds and one dashed intermolecular link | Rotate one schematic molecule to compare favorable and unfavorable alignment | Distinguish a covalent bond from the attraction between molecules |
| AI researcher · grouped-query attention | Eight query heads sharing two key/value heads in an illustrative configuration | Switch between 1, 2 and 8 KV heads with other dimensions fixed | Predict how KV cache storage scales and explain which dimensions stay fixed |
| Economics · price ceiling | Demand and supply meet at equilibrium, with a ceiling below it | Drag the ceiling across equilibrium. Show quantity demanded, quantity supplied and the gap | Predict when the ceiling stops binding |
| Literature · dramatic irony | Align a short passage with what the audience and a character know at that point | Move between lines to reveal when their knowledge diverges, citing the actual wording | Support an interpretation with a line. Preserve uncertainty and avoid spoilers beyond the selection |
| Beginning algebra · 2x + 3 = 11 | Two equal sides with paired groups and three loose units | Remove three from both sides, then split both sides into two groups | Explain why equality survives and check x = 4 by substitution |

These are acceptance scenarios. Never route by subject name or ship these examples as canned responses. Test a new passage, different numbers and unfamiliar terminology. When a diagram would distort a literary reading, use linked annotations on the text. Scientific sketches must disclose simplifying assumptions. Only show computed claims the runtime can check.

## Why the current design struggles

The [original brief](HONEYCOMB_INTELLIGENT_CANVAS.md) prioritized a cache race, small grounded answers and unobtrusive automatic scans. The implementation carries those choices into other subjects.

- [Planner](../canvas_planner.py) derives automatic mode from an empty question. A deliberate circle can therefore end in silence. The prompt also constrains labels to source text and teaches cache operations for general events.
- [Contract](../canvas_contract.py) limits the answer to 160 characters. [Runtime](../canvas_runtime.js) describes general steps in terms of cache state. Both can produce misleading explanations even when the model follows instructions.
- [Streaming](../swarm_engine.py) already emits versioned, self-contained scene updates. [Rendering](../canvas_render.py) builds compact and wide SVGs. Preserve the revision safeguards and measure time to actual paint before assuming the transport is slow.

## Proposed call sites

Illustrative interfaces only. The overlay owns one active manual lesson.

```ts
const lesson = lens.explain({ kind: "circle", crop, question: draft })
lens.explain({ kind: "ask", question, scope: approvedScreen })
lesson.interact({ kind: "select", target: "it" })
lesson.expand("attention")  // explicit follow-up if detail is missing
lesson.cancel()
```

Each example begins independently. A fresh manual request supersedes its predecessor. Automatic scans cannot overwrite an active manual lesson.

## Ownership and flow

1. **Swift and the overlay** own explicit intent, capture scope, OCR and cancellation. Only background scans may be quiet. Rank central terms locally and deduplicate relevant OCR. Prefer text when sufficient. Use only the authorized crop for ink, spatial evidence, pictorial content or weak OCR. Never widen a circle to the screen. Prepare space while inference runs.
2. **Python** checks for an exact session match and otherwise opens one model stream. The provider adapter owns model settings, schema support, prefix caching and usage accounting. Use Modal DeepSeek during development and test Nexus Auto for the buildathon. Never silently send a capture to another provider. Keep stable instructions first and variable inputs bounded. Separate document claims, background knowledge, illustrative examples and interpretations.
3. **The model** generates a sequence of teaching beats. Each adds a visible idea, a short caption and optional local behavior. Choose depth according to complexity and the learner’s question. A circle and a typed request deserve equal depth. Continue through the core explanation automatically. Reserve another call for genuinely new detail.
4. **WebKit** lays out the scene, measures real text, routes connectors and draws SVG. Keep stable IDs and retain local changes across refinements. A learner’s action interrupts the reveal. Revisions must never reset their edits. Use the existing obstacle solver and display-bound hit testing.

## Proposed contract

```ts
type Request =
  | { kind: "circle", crop: ScopedCrop, question?: string }
  | { kind: "ask", scope: ApprovedScope, question: string }
  | { kind: "followup", lesson: LessonId, state: LocalState, question: string }
  | { kind: "automatic", scope: ApprovedScope }

type Beat = VisualGroup & {
  caption: string
  basis: "source" | "background" | "illustration" | "interpretation"
  sources?: SourceId[]
}

type Lesson = {
  subject: string
  preview: Beat              // independently useful first drawing
  beats: Beat[]              // ordered additions to that drawing
  claims: Claim[]            // evidence and interpretation for each beat
  controls: Interaction[]    // validated local state transitions
  expandable?: string[]      // optional follow-up topic chips (expand on demand)
}
type Revision = { requestId: string, sceneId: string, rev: number,
                  phase: "preview" | "complete" | "partial", lesson: Lesson }
```

A beat carries its own paintable content, so the first one never waits for later group definitions. Subsequent beats extend stable IDs. The runtime composes three layers.

- **Visual structure** includes text spans, nodes, links, axes, matrices, equations, sequences and groups.
- **Custom geometry** includes bounded paths, transforms and annotations in local coordinates. Use measured labels and preserve aspect ratios.
- **Behavior** binds selections, dragging and steps to typed values, lookup, arithmetic and highlighting. Validate dimensions, references, finite ranges and operation limits. Require checked computation for quantitative simulations. Use a labeled static sketch when accuracy cannot be established. Prohibit arbitrary scripts, markup, external resources and native actions.

Compare strict ordered JSON streaming with independent JSON records using identical lessons. Select per adapter by time to first valid beat, quality, completion and cost. Neither encoding dictates the visual vocabulary. A possible first beat is

```json
{"kind":"equation","expression":"2x + 3 = 11","highlight":["+ 3"],"caption":"What can we take away from both sides to leave the two x groups alone?","basis":"source","sources":["o1"]}
```

Python validates complete records or closed fields, then emits cumulative snapshots over existing SSE. Use one versioned schema and shared Python and JavaScript fixtures. Accept only newer revisions for the active request, scene and capture generation. Drop malformed refinements. Mark the last useful visual incomplete on interruption. If none arrives, offer a scoped retry and count a diagram failure. Commit only accepted complete lessons for reuse.

### Spending and privacy

- Resolve unambiguous location lookups and interactions locally. Debounce background scans, skip unchanged captures and impose an independent cooldown and spend limit. Cancel upstream on Stop, Clear, Space change, supersession or disconnect. Measure any late usage.
- Reuse complete, validated lessons in memory for up to five minutes. Match scope, source digest, selected target, question, intent, depth, relevant prior state and schema/prompt version. Rebind anchors and recompute placement. Invalidate on scope loss, Clear, Space change or quit. Keep raw captures and text out of metrics.
- Treat 70 tokens to first useful drawing as an experiment. Trial 100–200 output tokens for simple ideas, 200–400 for relationships, 400–800 for architectures and 600–1,200 for simulations. Track actual completion times by complexity. Finish a coherent beat before deferring detail. Never truncate a sentence to meet a target. These ranges do not guarantee the latency targets.

## Architecture decision

| Option | First useful visual | New subjects | Cost and risk |
|---|---|---|---|
| Local topic templates with Python SVG refinements | Fast on a confident match | Requires library coverage | A guessed template can teach the wrong idea. Existing SVG compiler is reusable. |
| **Stream teaching beats and render in WebKit** | Depends on the first valid model record | Composes primitives at runtime | Requires a new renderer. Actual font metrics and local state stay together. |
| Model writes full SVG and scripts | Large output before validation | Broad visual freedom | Difficult to validate, resize and safely execute. Reject. |

Choose the second approach. Borrow stable identities and independently displayable frames from the first. Reserve space locally without guessing the topic. Use one renderer throughout a lesson. Keep the existing Python renderer for Canvas v1 and as a benchmark baseline. Accept the extra snapshot bytes initially for simple recovery and replay. Cap total scene size and coalesce updates per display frame.

## Speed and proof

Start the clock on pointer release or Return. Record capture, OCR, request dispatch, first model token, first validated beat, first painted beat and interactive completion. Use local monotonic timings and correlate by request ID. Confirm the paint marker against screen recordings. A heading, isolated box or spinner earns no credit.

| Proposed target | Measure |
|---|---|
| Acknowledgement under 50 ms | Local feedback |
| First useful visual under 900 ms median | Reader can explain a relevant idea without waiting for completion |
| Complete under 3 s median and 5 s p95 | All visible controls work and layout has settled |
| Interaction within a frame | Input to visible update on the test display, no network |
| Cost per successful explanation | Total spend including retries, discarded generations and follow-ups divided by successful learning tasks |

The earlier two-second server result covered one sample OCR request. Measure capture, network setup, model startup, generation, validation and visible paint separately. Compare cold and warm connections, provider-reported prefix hits when available and local cache hits separately. Record failure rates, input and output tokens and measured costs. Use token counts as a proxy when billing is unavailable. Report first-pass success alongside eventual success.

## Implementation gates after approval

1. **[x] Prototype the teaching experience.** *Implemented offline.* The v2 engine streams
   teaching beats as independent NDJSON records, validated in Python and painted
   progressively by the WebKit renderer (`lesson_runtime.js`): the preview beat is
   independently useful, later beats extend stable ids, learner state (drags, chosen
   options, current step) survives later revisions, reduced motion disables the
   entrance animation, and a click finishes the reveal instantly. Offline fixtures
   (`fixtures/canvas/lesson/contract/`) drive 39 acceptance/rejection cases through
   both language twins; the algebra flagship replays the failed-screenshot case.
   *Deferred to the live thread:* replaying the two failed screenshots with fresh
   streamed generations (5–10 runs each), screen recordings, and real-overlay
   placement comparison of direct annotation vs the anchored writing surface.
2. **[x] Prove breadth.** *Implemented offline.* All five flagship demonstrations
   (chemistry hydrogen bonding with molecule rotation, CS grouped-query attention
   with KV-head switching, economics price-ceiling drag, English dramatic irony
   line-walk, algebra balance scale) are authored as data fixtures in
   `fixtures/canvas/lesson/flagship/` — no subject templates, no routing by
   subject name — and all validate in both Python and JS and render + interact
   through the same engine (`tests/canvas/lesson_runtime.test.mjs`): econ P=60 →
   Qd 40 / Qs 20 / shortage 20 and shortage 0 above $80; GQA kv=8 → 512 vectors
   (1.0 of MHA); chemistry 180° → aligned; algebra steps reveal the checked
   substitution. *Deferred:* fresh live generations on unseen variants, multi-display
   spacing checks, cancellation/stale-update behavior in the real overlay.
3. **[x → offline half] Prove learning.** *Offline mechanism proven.* Each flagship
   has a transfer case (`fixtures/canvas/lesson/transfer/`) with new numbers, a new
   passage, or a new configuration; `python3 lesson_eval.py --transfer --offline`
   drives each the way a learner would — propose a candidate answer, let the
   engine's checked arithmetic confirm or refute it (x=5 checks, x=6 does not;
   $70 ceiling in the new market is non-binding; 185° aligns, 150° does not;
   4 KV heads → half of MHA's cache; the divergence line is found by walking).
   All five pass (`lesson_eval_report.json`). *Deferred to the live thread:*
   recruiting learners at the intended levels, the new-example prediction protocol
   versus a concise text explanation, and subject-reviewer accuracy checks.
4. **[x → offline half] Prove scalability.** *Offline harness proven.* 100 authored
   selections across ten disciplines (10 each, last 3 per discipline held out) live
   in `fixtures/canvas/lesson/eval/manifest.json`; `python3 lesson_eval.py
   --scalability --offline` runs the 70 non-held-out selections through the offline
   engine: 70/70 lessons validate, 70/70 useful (preview element + grounded bases),
   100% useful rate vs the 95% target, with per-discipline medians of local
   planning latency. *Deferred to the live thread:* live model generations for all
   100 selections, held-out final evaluation, time-to-first-beat paint, visual
   quality review, and provider-reported cost per successful explanation.

**Decision for review** — authorize the first prototype only. Judge whether the drawing makes a difficult idea click quickly enough to keep the learner in the flow of reading.
