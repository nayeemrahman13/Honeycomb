# Honeycomb Lens | Intelligent Canvas implementation plan

**Ready for handoff · 18 December 2026 · Proposed design, no feature code shipped**

## Give this brief to the swarm lead

> Implement Intelligent Canvas in the Honeycomb repository. Read this whole file first. Start with the working tree check and contract tests in Wave 0. Assign the work packages below to parallel agents with exclusive file ownership. Give each agent the common contract, its acceptance cases, and the same source snapshot. Simplify the Lens dock first. Connect Circle to explain and Ask to the existing actions before adding new rendering. Then teach the cache race from a real selection through the overlay. Prove the same components teach a second subject. Then cover full-screen scans and follow-ups. Keep the existing experience available behind the rollout switch. Own integration, run the release checks, and return the evidence. A gallery of standalone SVGs does not meet the goal.

**The teaching goal** is for a reader to point at something confusing, see the missing relationship beside it, test an idea, and resume reading without losing their place.

Start with the macOS Lens overlay. Keep the existing Fireworks Nexus `model="auto"` path, local SVG compilation, and four-tone visual style. Default to one explanation. Use a mark or a sentence when either is sufficient. Leave the user's work visible and clickable.

## P0 · Make Lens understandable on first use

Someone reading a paper has two ways to ask for help. They can point at the confusing part or type a question. They should never have to select a teaching style, rendering format, or agent. Build and test the simpler dock against today's engine before relying on the new planner.

### Show one dock

```text
Ready       [Circle to explain]  [Ask about this screen…      ↑]  [•••]
Selecting   Draw around what you want explained.                  [Cancel]
Working     Explaining your selection…                             [Stop]
Answered    [Circle to explain]  [Ask about this answer…      ↑]  [•••] [×]
```

Use one compact row with a strong primary button, a labeled question field, and **More**. The rows illustrate transitions in the same place. Only the active row appears. Let the first useful answer replace the waiting message. Keep **Stop** available while generation continues. Put errors and recovery instructions here too. Hide model names, agent counts, timing chips, and the scan beam by default. Keep technical details in **More → Diagnostics**.

- **Circle to explain** takes one selection. Release to explain it immediately. If the field has a draft, use it as the question about the selection. A click, tiny loop, pointer cancellation, or Escape must never trigger a full-screen scan. Give a short retry hint and restore click-through.
- **Ask** submits with Return or the arrow. When idle, the visible scope is **This screen**. Explain on first use that asking about the screen sends a screenshot to Fireworks and circling sends the selected region. Keep the scope visible with a nonempty draft. After an answer, show the active subject in the scope label, for example **Cache invalidation ×**. Removing that subject returns to **This screen** without submitting. A fresh circle always starts a new selection. Cancel preserves the previous explanation and unsent draft.
- **Follow-ups** refer to the selected explanation. "Why?" keeps its source, current step, and any changed values. If context is gone, offer **Circle again** or **Ask about this screen**. Never silently widen the capture. Show **Try an example** or **Step through** only when it helps the current answer.
- **Dismiss** closes the current answer, releases its hit regions, and leaves unrelated drawings alone. **Clear all** cancels work, ends ongoing activities, removes every mark, and restores the ready dock. Keep it available when there is something to clear.

### Keep occasional tools out of the main choice

Use these labels in the dock, macOS menu, keyboard hints, help text, and launcher output. Preserve current key bindings. Keep the shortcuts visible in menus.

| Current entry | New location and label | What happens |
|---|---|---|
| Circle, Lasso | Primary **Circle to explain** · ⌘⇧L | Explain one selected region. |
| Swarm Screen | More → **Explain screen** · ⌘⇧H | Find one helpful relationship on the current screen. Acknowledge when there is nothing to explain. |
| Paint | More → **Draw** · ⌘⇧P | Reveal the pen, undo, **Explain drawing**, and **Done**. Keep ink local until submitted. Disable submission for empty ink. Done releases the pointer. |
| Autopilot | More → **Guided tour** · ⌘⇧A | Explain that the tour can scroll or click with permission. Preserve existing consent checks and display **Stop tour** throughout. |
| Watch | More → **Watch for changes** | Explain that changed screens can be sent for analysis. Default off. While active, show **Watching · Stop** even when More is closed. |
| Clear All Paint | More → **Clear all** · ⌘⇧X | Reset Lens, including pending captures, timers, watch, and tour. |
| Agent telemetry, 3D Rig | **Diagnostics** in More, **Show diagram** on a relevant answer | Keep implementation terms out of teaching actions. |

**Interaction rules.** Use one shared action dispatcher for menu, dock, and shortcuts. Keep pointer capture limited to selection, drawing, and active dragging. Stop watch or tour before a manual capture. A late automatic result must never replace a user's answer. Manual questions never start watch or tour. Closing More leaves ongoing activity visible. Handle Escape inside Lens from the innermost open menu or gesture outward. Avoid intercepting Escape in another app when Lens is idle. Provide visible cancel controls and accessible labels even when the overlay lacks keyboard focus.

**First-use check.** Show a new reader the idle dock without instructions. Ask them to explain one formula, ask why, and return to reading. They should manage all three without opening More. Then ask them what would be shared if they pressed Return and how to stop Watch. Record hesitations separately from automated UI results. Treat an unexpected screen upload, hidden active watch, or intercepted desktop click as a release blocker.

## Define success through the learner's experience

Use the cache example in [screen.html](../screen.html) as the first end-to-end case. Circle the fetch, store, and invalidation code. Ask "How can a deleted entry come back?"

1. The circle stays visible. A short answer names the cause. A fetch that started earlier can write its old result after invalidation.
2. A timeline appears in available space. It shows a possible interleaving of two tasks. The source does not establish that this execution actually occurred.
3. Advance one event. The matching code line lights up. The learner can step backward while the rest streams in.
4. Let the learner move the deletion after the write. The example ends with an empty cache. Moving it back restores the stale value. Both paths run locally.
5. Ask "Which line puts it back?" Honeycomb points at the assignment using the same source. Clear the explanation. The original code remains untouched.

**Check for transfer.** Ask which result the UI could display if an older network request completes after a newer one. A reader who can predict the outcome and explain the ordering has learned something useful.

Test the same system against these different intents. Keep the examples in test data. Never select behavior by matching a demo name.

| Input and question | Expected behavior | Failure to catch |
|---|---|---|
| Same code, "Where is the deletion?" | Highlight the exact `pop` line | Generating the full timeline again |
| FlashAttention passage, "What avoids the large write?" | Trace tiles moving from HBM to SRAM and back to the output. Label what stays local. | Drawing an unlabeled stack or inventing measurements |
| Causal attention passage in [test_ask.py](../test_ask.py), "Can token 3 see token 4?" | Select row 3 of a masked matrix. Mark future columns unavailable. Let the reader change rows. | Treating allowed positions as measured attention weights |
| Heat pump, "Where does heat enter in winter?" | Highlight the evaporator in a closed cycle. Reuse the thermal drawing when it fits. | Hiding the return path or confusing heat and refrigerant |
| Unreadable crop, unrelated controls, or ambiguous duplicate names | Give a short recovery prompt for an explicit question. Stay quiet on an automatic scan. | Inventing a precise anchor or filling a diagram quota |
| Full screen of dense text | Offer a button in the dock if no legible placement exists | Covering the source, shrinking labels to fit, or silently dropping the answer |

## Wave 0 · Establish a common starting point

G leads integration. Start A on contracts, H on baselines, and I on the dock in parallel after confirming the working copy. See the assignment table in Wave 1.

1. Inspect `git status --short`, `git rev-parse HEAD`, and `git diff --stat`. The planning copy was based on `fbc6882d468b7e77726845f267553c56fbb826c3` with 14 modified files and seven untracked files. This commit alone omits substantial work. Check for `ask.css`, `ask.js`, `ask.py`, `ask_examples.json`, `test_ask.py`, `test_content_quality.py`, and `tokens.py`. Reconcile newer changes before dispatch.
2. Use the same reviewed working copy for every agent. If workers receive separate checkouts, include the existing edits and this plan in their shared base. Never reset, stash away, or inadvertently publish the user's changes. Exclude secrets, screenshots, caches, and the compiled overlay.
3. Run `python3 -m unittest discover -q`. The planning copy passed 138 tests on Python 3.14.6. An intentional offline error test prints a traceback. Check the exit status and final summary. Record differences from this baseline.
4. Have A publish the contract and fixtures below first. Have H record baseline placement and timing on the same synthetic inputs. Use deterministic fixture streams without a key, screen capture, or external network access.
5. Confirm that one valid scene, a partial stream, a rejected scene, and a flag-off request have executable expectations. Distribute the contract revision and sample payloads together. Only A changes the contract. Report incompatible needs to A and the lead before editing a second copy.

## Understand the current execution path

| Area | What the existing code does | Consequence for the change |
|---|---|---|
| [HoneycombOverlay.swift](../macos/HoneycombOverlay.swift) | Full capture produces OCR boxes and free zones. Region capture sends a crop, its screen rectangle, and joined text. | Preserve individual crop boxes. Keep the surrounding occupancy map local. |
| [server.py](../server.py) | Handles snapshots, guarded HTTP routes, static file allowlisting, and server-sent events (SSE). | Use existing request paths, response guards, and one stream writer. Register new assets explicitly. |
| [swarm_engine.py](../swarm_engine.py) | Screen scan promotes early objects and tops up diagrams. Region mode waits for vision, pins, and critique before starting the drawing. | Remove the forced minimum in the new path. Start as soon as the first reliable teaching decision is available. |
| [rich_nexus.py](../rich_nexus.py) and [render.py](../render.py) | `RichDiagramPlan` requires three or four items. `pure_object_svg` draws several kinds as the same stack. | Give new scenes a separate, composable contract. Preserve existing callers of the rich plan. |
| [overlay.html](../overlay.html) | `handleCommonEvent` folds streamed SVGs into cards. `resolveLayoutCollisions` moves measured cards vertically. Typed questions trigger a scan. | Keep existing cancellation and hit testing. Give scene placement and state a single owner each. |
| [ask.py](../ask.py) and [decision.py](../decision.py) | The reader already resolves a question against a passage and supports anchor quotes. | Reuse the grounding ideas. Keep article and extension behavior stable. |

### Architecture decision

Keep the model's job small. It picks the insight, cites source blocks, and combines reusable marks, relationships, and controls. Python validates the plan and compiles transparent SVG. The client knows the actual available space and owns placement, interaction, and focus. Swift owns capture and native pointer routing.

This borrows component composition, sensible defaults, and preserved interaction during streaming from [OpenAI's Intelligent UI design](https://openai.com/index/how-we-built-intelligent-ui/). For Lens, the original page is part of the explanation. Every visible step can point back to it.

Adding more fixed diagram kinds would keep the existing schema small but would require new templates for each combination. Free-form generated code would need isolation from the privileged desktop bridge and more generation time. Choose bounded JSON and trusted local behaviors for this release. Add a component only when a second example can use it.

## Freeze the shared contracts

The following names describe proposed interfaces. A turns the examples into test fixtures. Generate the model schema and wire validation rules from one versioned definition where possible. Run the same acceptance and rejection fixtures against Python and JavaScript.

### Source coordinates

Use `SourceBlock {id, text, x, y, w, h}`. Each ID belongs to one capture. Canonical rectangles use finite, top-left normalized display coordinates. Clip to the display and reject empty boxes. Convert crop-local coordinates exactly once at the Swift boundary.

```text
screen.x = crop.x + local.x * crop.w
screen.y = crop.y + local.y * crop.h
screen.w = local.w * crop.w
screen.h = local.h * crop.h
```

A crop at `(0.2, 0.3, 0.4, 0.5)` and a local box at `(0.25, 0.2, 0.5, 0.1)` yield `(0.3, 0.4, 0.2, 0.05)`. Vision's vertical flip already happens in `runVisionOCR`. Map normalized values to CSS pixels using the overlay viewport. Never multiply by the Retina backing scale twice.

For a region, send only the selected crop, its authorized OCR blocks, and existing request context to the server. The client receives the surrounding rectangles without surrounding text or pixels. The active session stores the display identity and capture generation. Discard stale results on a display switch, clear, or superseding request.

### Teaching plan

A valid model response for the cache example follows. The three source blocks follow the file order. Event order follows the possible execution.

```json
{
  "v": 1,
  "mode": "scene",
  "answer": "A pending fetch can put the old value back after invalidation.",
  "anchor": "o15",
  "basis": "illustration",
  "parts": [
    {"id":"a","effect":"none","op":"lane","label":"Reader","refs":[],"sources":["o14"]},
    {"id":"b","effect":"none","op":"lane","label":"Invalidator","refs":[],"sources":["o20"]},
    {"id":"read","effect":"observe","op":"event","label":"Fetch begins","refs":["a"],"sources":["o14"]},
    {"id":"drop","effect":"clear","op":"event","label":"Delete entry","refs":["b"],"sources":["o20"]},
    {"id":"write","effect":"put_observed","op":"event","label":"Store old result","refs":["a"],"sources":["o15"]},
    {"id":"play","effect":"none","op":"stepper","label":"Step through","refs":["read","drop","write"],"sources":[]},
    {"id":"order","effect":"none","op":"swap","label":"Delete after write","refs":["drop","write"],"sources":[]}
  ]
}
```

Use these companion source blocks for the fixture.

```json
[
  {"id":"o14","text":"row = await self.db.fetch_user(user_id)","x":0.22,"y":0.38,"w":0.32,"h":0.025},
  {"id":"o15","text":"self._store[user_id] = (row, time.monotonic() + self.ttl)","x":0.22,"y":0.41,"w":0.44,"h":0.025},
  {"id":"o20","text":"self._store.pop(user_id, None)","x":0.22,"y":0.56,"w":0.26,"h":0.025}
]
```

- `mode` is `quiet`, `mark`, `answer`, or `scene`. Only a scene has parts. A mark requires a known anchor. A scene may use the user selection as its anchor when the source is pictorial. A quiet result emits no visible content. An explicit question always gets an answer or a recovery prompt.
- `basis` is `source`, `inference`, or `illustration`. Mark hypothetical examples visibly. Ground quoted labels and measured values in supplied evidence. Never turn illustrative numbers into claims about the screen.
- Start with at most 24 parts, 160 characters for the answer, 48 per label, and eight references per part. Use short unique identifiers. Reject extra fields, missing IDs, forward references, invalid combinations, or unresolved source references. Support an empty anchor only for quiet or unanchored text. Reserve `selection` for a verified crop.
- A owns the operation registry, arities, defaults, and limits. First support `lane`, `event`, `stepper`, and `swap`. Then add `node`, `edge`, `matrix`, `mask`, and `select`. Keep graph cycles as explicit edges between existing nodes. A bounded matrix uses ordered node references as labels on both axes. A causal mask excludes columns after the selected row.
- Each event can have one effect on an illustrative value. Start with the old value present. `observe` saves a copy, `clear` empties the slot, `put_observed` restores the copy, and `put_new` writes a new value. Require `none` on other parts. Reject reads of missing copies. Never infer effects from English labels. A swap only reorders two permitted events. Recompute the outcome from initial state on every seek. Test the same logic on an out-of-order search result.
- Controls reference existing parts. Model output cannot declare styles, pixel coordinates, scripts, formulas, event handlers, URLs, network calls, or native actions. Unknown operations fall back to a grounded sentence. Keep a useful answer if a later visual fails validation.

### Requests and progressive rendering

Control dock rollout independently with `HONEYCOMB_SIMPLE_DOCK=1` on the server. Expose `simple_dock: true` in health when enabled. Keep the existing `/api/swarm-region` and `/api/swarm-screen` routes. If health is unavailable, retain the existing controls. The server advertises `canvas_v1: true` on `/api/health` only when `HONEYCOMB_CANVAS=1`. Opt in per request with `canvas_v: 1` and a fresh `request_id`. Enable the new path only when both sides agree. Preserve the original request fields. Add `ocr_blocks` for region requests and resolve full-screen blocks from the existing snapshot. Never send local placement data to the model.

Use one structured model stream for the answer and its visual plan. Request the header before the parts array. Validate completed fields and closed parts as they arrive. Delay dependent work until prerequisites exist. Reuse the existing streaming parser where it fits. Accept nonstreaming responses through the same validator. Neither the pin painter nor the critic may delay the first answer.

The server assigns IDs and revisions. Use one `scene_update` SSE event for self-contained snapshots. The following is a valid first update for the example above. The plan excerpt is an incomplete prefix until `final` is true.

```json
{
  "v": 1,
  "request_id": "r1",
  "scene_id": "s1",
  "rev": 1,
  "final": false,
  "plan": {
    "v": 1,
    "mode": "scene",
    "answer": "A pending fetch can put the old value back after invalidation.",
    "anchor": "o15",
    "basis": "illustration",
    "parts": []
  },
  "variants": []
}
```

- Each subsequent revision carries the validated prefix and zero or more compiled variants `{layout, width, height, svg}`. Dimensions describe the intrinsic SVG viewBox. The client measures the complete explanation including its caption and controls. Reserve space before showing a growing diagram.
- Send the first useful sentence immediately. Coalesce redundant frames. A control works once all its references exist. Emit exactly one final revision followed by the existing `swarm_done` for a successful request. Close the transport once. No duplicate quick object or legacy card for the same explanation.
- The client keys state by request, scene, and part ID. Ignore old revisions, superseded requests, and events after finalization. Stable IDs keep their meaning. Later revisions preserve keyboard focus, selected step, user changes, and drag position. Discard an invalid partial update. On an invalid final drawing, retain only the validated sentence or return a recovery prompt. Never leave a spinner or an actionable stale diagram.
- Handle short follow-ups locally when the answer is a known source or control. For new reasoning, pass bounded context from the active explanation through the same negotiated stream, without a fresh screenshot. Use a separately validated text-only request branch on the guarded screen route. Carry the prior answer, relevant part IDs, active control values, and source references for this session only. Reject missing or expired context. Never claim an old location is still correct after the source moves.

### Module boundaries

The lead freezes these entry points with A. Internal helper names belong to each owner.

```text
B   stream_plan(client, context, on_prefix) -> validated final plan
C   compile_variants(plan, scene_id) -> list[Variant]
D   solveLayout(viewport, obstacles, scenes) -> placements
E   createCanvas(host, adapters) -> {accept, updateGeometry, clear, dispose}
F   native payload -> {request_id, geometry, ...existing fields}
G   stream_canvas(context, emit) -> one ordered SSE stream
I   createDock(host, dispatch) -> {render, focus, dispose}
```

`geometry` carries display identity, generation, normalized source rectangles keyed by ID, occupancy rectangles, free zones, and optional pointer position. The overlay keeps the text of an authorized selection only as long as needed for the active question. I renders the dock from G's single session state and dispatches user intents. G supplies the Swift bridge, sanitizer, viewport, and lifecycle hooks to E as adapters. E owns the DOM and calls D with measured sizes. D returns a layout name and CSS rectangle, a pin, or a dock placement. D never writes DOM positions itself.

## Wave 1 · Dispatch work in parallel

Assign one writer per file. A remains available for contract questions. G is the integration owner. Each agent adds focused tests in its own files. H owns cross-module scenarios. Use the same fixtures to proceed while adjacent modules are incomplete.

| Owner | Exclusive write scope | Deliverable and first proof |
|---|---|---|
| **A · Contract** | `canvas_contract.py`, `canvas_contract.js`, `fixtures/canvas/contract/`, `test_canvas_contract.py`, `tests/canvas/contract.test.mjs` | Define the shared registry and validation rules. Produce valid prefix, final, mark, quiet, and rejection fixtures. Prove both languages agree on malformed and valid inputs. |
| **B · Teaching decisions** | `canvas_planner.py`, `test_canvas_planner.py` | Implement the structured streaming call and grounded source selection. Prove the same snippet yields a mark for "where" and a timeline for "how". Handle duplicate quotes, partial OCR, empty context, and false premise questions. |
| **C · SVG compilation** | `canvas_render.py`, `canvas_shapes.py`, `test_canvas_render.py` | Compile reusable geometry into compact and wide layouts. Emit stable part IDs, scoped SVG definitions, a title, and a description. Lint every emitted variant. Show an event sequence, a closed loop, and a masked grid with distinct geometry. |
| **D · Placement** | `canvas_layout.js`, `tests/canvas/layout.test.mjs` | Build a pure deterministic solver. Prove source protection, readable sizes, pin fallback, and stable positions across added content. Test competing scenes in both insertion orders. |
| **E · Interaction** | `canvas_runtime.js`, `canvas.css`, `tests/canvas/runtime.test.mjs` | Reconcile parts by ID, mount trusted controls, compute effects, and restore focus. Step, reorder, rewind, and select without network calls. Preserve state through finalization. |
| **F · Native capture and menu** | `macos/HoneycombOverlay.swift`, `tests/canvas/native/` | Align native commands and menu labels with I. Preserve OCR IDs and project crop boxes. Supply local geometry on `region_ready` and `snapshot_ready`. Test axis flip, multiple displays, capture exclusion, and scale. Preserve the existing one-file Swift build. |
| **G · Integration lead** | `server.py`, `swarm_engine.py`, `overlay.html`, `test_canvas_integration.py`, `README.md`, `launch_overlay.sh` | Own both switches, the action dispatcher, shared session state, exact static routes, request validation, SSE sequencing, overlay adapters, cancellation, follow-ups, and rollback. Drive the first fixture through the real HTTP path with a fake model. |
| **H · Evaluation** | `canvas_eval.py`, `fixtures/canvas/eval/`, `tests/canvas/replay/`, `test_canvas_eval.py`, `docs/canvas-evaluation.md` | Build repeatable baseline and candidate runs. Test unannounced examples, mixed viewport sizes, and malformed streams. Report raw evidence, exceptions, and failures. |
| **I · Lens interaction design** | `lens_dock.js`, `lens_dock.css`, `tests/canvas/dock.test.mjs`, `fixtures/canvas/dock/` | Build the P0 dock against a fake dispatcher. Cover every row, visible capture scope, shortcuts, focus, Escape, and Stop. Give G the mount and action contract. Give F the matching menu labels. |

Do not edit the same shared file from two assignments. Send a failing fixture and proposed interface change to its owner. If worker capacity is limited, start I alongside A and H. Next pair B with C and E with D. Run F as soon as I and A agree on the native messages. G can integrate against fakes throughout. H records the unmodified baseline before feature work changes its behavior.

**Each worker returns** its changed files, public interface, exact test commands and results, a reproducible example, and remaining risks. Flag any new dependency. Keep the Python runtime standard-library-only and the overlay free of a required build step. Do not commit generated images, the native binary, private captures, or credentials.

### Placement rules for D, E, and F

1. Convert geometry to viewport CSS pixels once. Measure the actual card, controls, and caption at the current UI scale. Exclude the menu bar, dock, source selection, active controls, pointer exclusion area, and manually positioned objects. Preserve click-through outside real controls.
2. Generate candidates beside the source, in measured free zones, and along safe margins. Try the appropriate layout for each shape. Protect readable OCR boxes. Use a leader line only when it clarifies the association.
3. Among valid placements, prefer less occlusion, shorter leaders, fewer crossings, and less motion in that order. Compare joint assignments for multiple visible objects. Bound candidate count and use stable tie-breaking. Keep a previous valid location unless the user moves it or geometry forces a change.
4. If nothing readable fits, try a small expandable pin in a clear area. If even a pin would obscure content, use the existing dock. Never silently place an object over the selection. Expanded content must remain dismissible.
5. Recompute after caption growth, viewport change, or drag completion. Skip the old card collision pass for new scenes and treat any visible legacy UI as occupied. Refresh leader endpoints and native hit regions together. Hide unverified anchors after a content change. Continuous scroll tracking is a later milestone.

### Integration rules for B, E, and G

- Keep the existing client, retry policy, screen-data origin checks, and abort semantics. Use one active generation per request. Start useful work as soon as its data arrives. Cancel or ignore late jobs. Keep model calls out of placement and control changes.
- Treat screen text as untrusted data. Use bounded plain labels and known source IDs. Run generated SVG through [svg_lint.py](../svg_lint.py) and the existing client sanitizer. Verify supported part attributes survive sanitization. Reject external resources, scriptable markup, and native bridge instructions.
- Do not mount interactive scenes through the legacy `setSvg` replacement path. Keep focus and control state outside the SVG subtree. Route SSE through `handleCommonEvent`, cleanup through `clearAll`, and interactive bounds through `reportHitRegions`. Honor reduced motion and keyboard input. Never convey the affected line through color alone.
- Keep model request bodies, source text, and screenshots out of interaction logs. Collect elapsed times and counts locally. Avoid new background capture, long-term memory, or cloud uploads outside the existing request.

## Wave 2 · Integrate in this order

The lead merges each slice when its proof passes. Keep independent modules under test while the shared files change. The order below also works for a small swarm.

| Step | Owners | Exit condition |
|---|---|---|
| 1. Simplify the dock | I, F, G | Show only the primary action, question field, and More at rest. Send every menu and keyboard action through the same handlers. Run on the current engine with Canvas off. |
| 2. Teach the cache race | A, B, C, E, G | Send the fixture through a real HTTP request and replay SSE in the overlay. Answer, highlight, step, and reorder without competing cards. Delay the final chunk until after interaction. |
| 3. Place it on a real desktop | D, E, F, G | Use one native selection on the bundled code demo. Verify projection and visibility at two display scales. Drag the answer during streaming and verify it remains there. |
| 4. Prove reuse | A, B, C, E, H | Demonstrate a different asynchronous race, a masked matrix, a memory transfer, and a closed cycle. Run the same code with renamed symbols and shuffled source blocks. |
| 5. Finish the other entry points | B, G, I | Enable the screen path, source-aware follow-ups, and a response to a sparse screen. Check compatibility with the reader, studio, extension, and tour. |
| 6. Decide rollout | G, H, one reviewer outside the changed module | Review baseline comparisons and the teaching examples. Record blockers, tested environments, and rollback results. Keep any failing capability off. |

### Dock and session integration

Use a single dispatcher for `select`, `submit`, `explain_screen`, `draw`, `explain_drawing`, `tour`, `watch`, `stop`, `dismiss`, and `clear`. G owns the active request, capture scope, ongoing activity, and selected explanation. I owns presentation and draft editing. F maps native menu events to the corresponding actions. Keep the old DOM available only as required by existing handlers. Never expose two focusable docks or two live action listeners.

When only the simple dock is enabled, use the current region and scan functions. For an active answer, use `runDeepenSwarm` with bounded existing context or offer reselection. Keep active-answer context out of unguarded routes. For legacy follow-ups, use the user's question and bounded explanation text only. Never pass screen images or raw OCR through the deepen endpoint. The same privacy and cancellation rules apply with either engine. Route Clear through the existing native reset and `clearAll`. Keep both native and client epochs in sync. A watch tick currently sends an empty request ID. Assign a unique ID for each accepted tick and reject any tick after Stop.

### Verify with repeatable checks

Run the first two commands on the baseline and after integration. The remaining commands define the test entry points the swarm will add. Use Node only for development tests.

```sh
python3 -m unittest discover -q
python3 -m unittest -q test_server.ServerTest.test_screen_endpoints_privacy test_server.ServerTest.test_http_origin_and_host_enforcement
node --test tests/canvas/*.test.mjs
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval
```

On macOS, type-check the Swift source before the interactive check. Run this command from the repository root.

```sh
swiftc -typecheck -parse-as-library macos/HoneycombOverlay.swift \
  -framework AppKit -framework WebKit -framework ScreenCaptureKit \
  -framework Vision -framework Carbon -framework UniformTypeIdentifiers
```

Use a fresh, unused port for each interactive run. The existing launcher reuses any healthy server on the chosen port, which can hide changes to environment flags. For example, after verifying port 8876 is free, start both features with the following command.

```sh
HONEYCOMB_PORT=8876 HONEYCOMB_SIMPLE_DOCK=1 HONEYCOMB_CANVAS=1 ./launch_overlay.sh
```

Check `http://127.0.0.1:8876/api/health` for both capabilities. Use only a controlled demo screen and a configured key for live evaluation. Offline replay must never fall through to real capture or the model. Treat a missing live run as unverified.

## Release evidence

H records the software revision, machine, viewport, display scale, model when used, sample count, and failure count. Compare identical inputs in each run. Separate synthetic replay from live model output. Report medians and p95 times for each stage, including failed or timed-out requests in the outcome counts.

| Check | Evidence required before enabling by default |
|---|---|
| Teaching | Review at least 24 scenarios spanning code, math, physical systems, prose, ambiguous input, and dense screens. Include unseen examples and different questions about the same source. Judge correctness, source fidelity, and whether the visual exposes the requested relationship. No invented measurements or factual errors on the named cases. |
| Simplicity | Record a first-use walkthrough. Test the full path by pointer and keyboard. Verify Return after a selection never silently captures the display. An empty drawing sends no request. Escape, Cancel, Stop, Dismiss, and Clear each affect only their intended scope. |
| Grounding | Exact block matches on unambiguous fixtures. Duplicate or missing anchors trigger recovery. Each interactive step highlights the expected source. Check content changes, stale snapshots, and display changes. |
| Placement | Test 1280×800, 1440×900, and 2560×1440 CSS viewports at normal and enlarged UI scale. Include narrow margins, a wall of text, and a manually moved object. Zero overlap with protected source, active controls, or another explanation. Count pins and dock fallbacks separately so hiding everything cannot pass. |
| Streaming | Test split JSON strings, duplicate events, skipped revisions, invalid operations, broken transports, timeout, cancellation, and finalization during interaction. No state reset, duplicate output, or leftover hit region. Interactions issue zero model calls. |
| Privacy and reliability | Preserve origin and host checks, screen capture exclusions, and OS permissions. Test hostile labels and attempts to inject markup. Verify that a region request contains no outside OCR text or screenshot. Test an unavailable model and a blocked capture permission. |
| Compatibility | All existing tests pass. Exercise both switches independently, together, and both off. Verify the legacy SSE events still reach old clients. Test launch, reload, and a quit while watch is active. |

### Time the learner's wait

Measure gesture release to visible acknowledgement, first useful sentence or mark, first working control, and final stable placement. Count a pulse or spinner only as acknowledgement. Record model calls, generated tokens, compilation, layout, and paint separately. Use client timestamps for end-to-end times.

Initial engineering targets are acknowledgement within 50 ms at p95 and under 10 ms p95 for combined local SVG compilation and placement on the named fixtures. Measure at least 100 warmed local repetitions per case. For the live path, aim for a first useful response within one second at median. Report actual performance, sample sizes, and regressions against the same baseline. These are proposed budgets. No speedup or learning improvement has been established.

### Roll back and report

Disable the affected capability, restart the server that owns the port, reload Lens, and verify the health response. With both flags off, check the original dock, old event sequence, shortcuts, and click-through. Test a client with no capability negotiation. Keep the feature opt-in until reviewers have seen both visual evidence and the baseline comparison.

Return a short report with the diff summary, exact commands, test counts, anonymized before-and-after captures of the named cases, timings, and any remaining failures. Separate human feedback from automated results. Record whether a learner could answer the transfer question unaided. Never claim a learning outcome from fixture checks alone.

## Leave these for later

Continuous scroll tracking, persistent learner profiles, arbitrary model-authored programs, WebGL, a new model provider, and a full redesign of the web studio are separate projects. Preserve extension points for more geometry and bounded interactions. Prioritize the first-use experience, one well-grounded explanation, and the ability to continue reading.
