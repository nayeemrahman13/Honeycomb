# Honeycomb Lens — Screen-Reading, Screen-Painting & Computer-Use Fireworks Nexus Swarm

Honeycomb turns the empty negative space beside technical articles into interactive diagrams using a **2-stage Decision Model**, **hands-free voice control**, a **Modal-hosted LLM**, and a **zero-dependency Python SVG compiler**.

> **180-char Project Overview:**
> Honeycomb reads any live screen with Apple Vision + a parallel Fireworks Nexus `model="auto"` multimodal swarm, then paints interactive isometric diagrams & ink over empty space.

Instead of asking the LLM to write full SVG markup, Honeycomb requests a small JSON diagram plan and compiles it to interactive SVG locally.

Honeycomb Lens turns **any live app on your desktop** (Preview PDFs, arXiv papers, VS Code, Safari, Keynote, YouTube, Terminal) into an interactive, quiet visual workspace:
1. **Reads your live screen** (`ScreenCaptureKit` excluding its own overlay window + on-device Apple `Vision` OCR + local negative-space map + **Fireworks Nexus `model="auto"` Multimodal Vision**).
2. **Unleashes a parallel Fireworks Nexus `model="auto"` Swarm** (10–12 concurrent open-weight agents across 2 waves over a 32-socket keep-alive HTTPS pool; the server pre-warms 16 sockets at startup) that streams real-time SSE telemetry while planning architectural ink markup, pitfall/insight pins, interactive 4-tone isometric diagrams, and critic takeaways.
3. **Paints directly onto your desktop** via a native **Swift 6 transparent click-through overlay** (`macos/HoneycombLens.swift`): animated brackets/underlines, curved Bezier leader arrows, **Circle-to-Explain** lasso, **Freehand Screen Ink** ("Ask About Ink" composites your hand-drawn circles/arrows onto the screen for Nexus Vision), **Pure Floating 4-Tone Isometric 3D Objects** (`render.pure_object_svg` — borderless transparent desktop sculptures with hover-only micro-controls and frosted-dark spatial captions), **Real-Time Streaming Quick-Explain Objects** with progressive `rig_frame → rig_step` SVG assembly, an **Active Computer-Use Autopilot** cursor, and **Live macOS HiDPI/4K resolution auto-scaling** (`didChangeScreenParametersNotification`, `--ui-scale`, `HONEYCOMB_SCREEN=LG` display pinning).

---

## Quickstart (Zero `pip install`, Pure Python 3 Stdlib + Native Swift 6)

1. Modal is the default for Lens and `python3 server.py`. Create `~/.config/honeycomb/modal.json` with your deployment's `host` (a bare `name.region.modal.direct` hostname), `model`, and `key`. Keep this file private. To use Fireworks explicitly, run `./launch_lens.sh --nexus-model auto` or set `HONEYCOMB_PROVIDER=nexus` before starting the server.

2. **Hero Mode — Native macOS Transparent Desktop Overlay** (floats over ANY app with click-through & global hotkeys):
   ```bash
   ./launch_lens.sh
   ```
   - `⌘⇧H` — **⚡ Explain Screen** (reads active display + paints ink, insight pins & isometric diagrams)
   - `⌘⇧A` — **▶ Autopilot Tour** (3-step computer-use guided tour with animated swarm cursor)
   - `⌘⇧L` — **◯ Circle to Explain** (lasso any equation, chart, or code block on screen)
   - `⌘⇧P` — **✎ Paint Ink** (draw on screen in 4 inks, then click **⚡ Ask About Ink**)
   - `⌘⇧X` — **✕ Clear All Paint**
   - Menu bar `⬡ Honeycomb` also offers **Toggle Live Watch** (auto-scans when on-screen text changes — see Data Transmission below) and **Enable OS Computer-Use (Accessibility…)**.

3. **Cross-Platform Web Studio (macOS / Linux / Windows — for Judges & Browser Testing)**:
   ```bash
   python3 server.py
   ```
   - **http://127.0.0.1:8765/screen** — Live **Screen-Swarm & Paint Studio** (`getDisplayMedia` live screen share, 1-click Mac capture, or 3 built-in HD demo scenes: *FlashAttention Paper*, *VS Code Cache Race*, *Heat Pump Spec* + live parallel worker telemetry rail).
   - **http://127.0.0.1:8765** — Interactive Tufte Negative-Space Marginalia Reader + Voice Companion + Live Raw-SVG vs Honeycomb Race.
   - **http://127.0.0.1:8765/gallery** — Offline gallery of rich isometric benchtop rigs & 56 benchmark cases.

The base URL may include a path prefix and an optional trailing `/v1`; do not include `/chat/completions`. HTTPS is required except for loopback HTTP endpoints at `127.0.0.1`, `[::1]`, or `localhost`. If the endpoint expects Bearer authentication, set `MODAL_LLM_API_KEY` in the server environment; otherwise leave it unset. The endpoint must support OpenAI-compatible chat completions, SSE streaming, and `response_format.type="json_schema"` (as provided by vLLM structured outputs). The health endpoint checks configuration without contacting Modal.

4. **Chrome Extension (Any Webpage — Wikipedia, arXiv, Substack, MDN)**:
   - Keep `python3 server.py` running locally on `127.0.0.1:8765`.
   - Open `chrome://extensions` → **Developer mode** → **Load unpacked** → select `extension/`.
   - Copy Honeycomb's extension ID. Generate a unique pairing token with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Restart the server with `HONEYCOMB_EXTENSION_ID` and `HONEYCOMB_EXTENSION_TOKEN` set in its environment, then save the same token in the extension popup. The built-in reader does not need pairing; the server only binds to loopback.
   - Visit any article, click the Honeycomb icon → **Illustrate Negative Space** (or highlight any phrase / use the floating Voice Push-to-Talk pill).
   - Article text, selections, and voice transcripts are sent to the configured provider endpoint when generating a diagram. Chrome's speech recognition may also use a remote service.

5. **Run the 26-Agent Fireworks Nexus Build, Audit & Stress-Benchmark Swarm**:
   ```bash
   python3 nexus_build_swarm.py
   ```
   Fires 26 concurrent `model="auto"` agents across 3 waves (6-agent codebase security/concurrency audit, 16-scenario diagram stress benchmark + live multimodal screen vision, and 3-agent buildathon rubric review) and saves reproducible evidence to `swarm_eval_report.json`.

---

## Architecture

| Module | Role |
|---|---|
| `swarm_engine.py` | **Parallel Fireworks Nexus `model="auto"` Multimodal Swarm**: 32-socket keep-alive HTTPS pool (`reasoning_effort="none"`; server pre-warms 16), 2-wave full-screen perception/diagram/critic swarm (up to 12 concurrent agents), 5-agent Circle-to-Explain / Interpret-My-Ink region swarm (3 wave-1 + 2 wave-2), 3-agent Swarm Deeper fan-out, and 3-agent Computer-Use Autopilot planner + deterministic OCR/Vision fusion & negative-space slot allocator. |
| `macos/HoneycombLens.swift` + `launch_lens.sh` | **Native macOS Swift 6 Transparent Desktop Overlay**: multi-monitor `ScreenCaptureKit` capture (excluding self while staying visible to QuickTime/Loom screen recordings via `sharingType = .readOnly`), on-device Apple `Vision` OCR, local 24×14 negative-space grid, ink PNG compositing, ~33 Hz click-through `NSWindow` + `WKWebView`, Carbon global hotkeys, Live Watch OCR diffing, and `CGEvent` computer-use actuator (when Accessibility is granted). |
| `overlay.html` + `screen.html` | **4-Layer Painting Canvas & Live Telemetry UI**: architectural SVG ink/brackets/curved Bezier leader arrows, freehand ink & lasso `<canvas>`, draggable interactive 4-tone isometric cards, animated Autopilot cursor, and live parallel worker telemetry HUD. |
| `nexus_build_swarm.py` | **26-Agent Fireworks Nexus Audit & Stress-Benchmark Swarm**: audits Honeycomb's own Python/Swift/JS files in parallel (catching real bugs such as `CGEvent` cursor positioning & SSE error handling), stress-tests 16 diagram scenarios + live screen vision, and writes `swarm_eval_report.json`. |
| `decision.py` | **2-Stage Decision Model**: Stage 1 scores up to 200 paragraphs and allocates non-overlapping negative-space slots; Stage 2 selects concepts, generates diagrams concurrently, and resolves voice locally for controls or via the configured provider for diagrams. |
| `doe_nexus.py` / `rich_nexus.py` / `nexus_transport.py` | Shared bounded keep-alive transport, Modal chat completions (`MODAL_LLM_BASE_URL` / `MODAL_LLM_MODEL`), Fireworks legacy key mode, structured JSON output, and a local Boolean short-circuit fast path. |
| `render.py` + `iso_bench.py` + `iso_rigs_extra.py` + `svg_lint.py` | **Zero-Dependency Microsecond SVG Compiler & 8-Rule Quality Gate**: compiles 6 4-tone isometric benchtop rigs + classic layouts locally with 0 `svg_lint` violations in the saved stress run, plus `pure_object_svg` for borderless floating 3D sculptures and progressive `rig_frame → rig_step` streaming assembly. |
| `server.py` + `reader.html` + `extension/` | Pure stdlib `ThreadingHTTPServer` with thread-safe chunked SSE streaming, optional `HONEYCOMB_EXTENSION_ID` / `HONEYCOMB_EXTENSION_TOKEN` pairing, CSP-protected reader, 2-stage negative-space decision model, voice companion, and MV3 Chrome extension (`Shadow DOM` isolation + shared `diagram-controls.js`). |

---

## Saved Benchmark Evidence & Verification

Run offline tests and live benchmarks yourself:
```bash
python3 -m unittest -v                  # offline unit tests (no API key needed)
python3 nexus_build_swarm.py            # 26-agent live Fireworks Nexus model="auto" audit + stress swarm
python3 benchmark.py > new-results.json # 56-case live benchmark (configured Modal model or Nexus)
python3 benchmark.py heldout_cases.json # Separate evaluation cases; layout checked automatically
python3 rich_nexus.py > rich-results.json # 10 rich everyday/science topics on the configured model
python3 studio.py                       # Regenerate offline gallery.html
```

The table below reports only what is stored in the committed result files (historical runs — rerun for current measurements; the harness does not automatically score factual accuracy). Timing definitions matter:
- **Wall time** is elapsed time measured around a concurrent batch.
- **Estimated sequential time** is the sum of individual agent/call latencies; it is not a separately measured sequential run, and any speedup computed from it is an estimate.
- **Prewarm** is excluded from benchmark timers (see notes). Prewarm duration is not saved in the result files.

| Saved Evidence | Measured Result | Definitions & Notes |
|---|---|---|
| `swarm_eval_report.json` — 26-agent build, audit & stress swarm | **9.66 s wall**, **26/26 agents succeeded**, **4.62× speedup** | 4.62× is computed against `estimated_sequential_ms` (44.65 s, sum of agent latencies), not a measured sequential run. **41,532 tokens** @ **762.8 agg tok/s**; Nexus Auto routed across `deepseek-v4p1-flash-1214-ultrafast` & `glm-5p3`; **16/16** stress SVGs `svg_lint` 0-violation; live vision test ok in **1.33 s** (1,354 tokens). 24 sockets pre-warmed before the timer; prewarm excluded. |
| `new-results.json` — 56-case batch (`benchmark.py`) | **0 errors**, **56/56 layout-kind matches** | Match means `kind == want` (diagram layout type), **not content accuracy**; the `check` field is an expected-answer note and is not machine-scored. 4 rows were answered by the local `local-boolean` fast path (no Nexus call); 52 by `deepseek-v4p1-flash-1214-ultrafast`. Cold per-call latency: median **1.19 s**, max **1.93 s**, sum **66.5 s**. Repeat-call median **2.3 ms**; uncached SVG compile median **63.7 µs**. No batch wall time is stored in this file. `benchmark.py` pre-warms 56 sockets before starting its timer (`prewarm=False` for the batch), so prewarm is excluded. |
| `results.json` — earlier 56-case run | **53/56 layout-kind matches**, sum of per-call latencies **62.25 s** | The 62.25 s figure is a sum of per-call latencies, not a measured wall time; a speedup against it would be estimate-based. |
| `rich-results.json` — 10-topic rich isometric batch (`rich_nexus.py`) | **2.39 s wall**, **10/10 ok**, p50 **1.74 s** | **12,418 tokens**; all 10 routed to `deepseek-v4p1-flash-1214-ultrafast`; prewarm excluded from wall timer. This is the rich-plan batch, not `/api/swarm-screen`. |

**Not backed by committed result files:** native macOS capture/OCR latency, `/api/swarm-autopilot` wall time, and streaming quick-explain timings are not recorded in any saved JSON here; previously quoted numbers for those paths were local observations and are intentionally not repeated as verified metrics. Re-run the relevant workflow to measure them.

---

## Data Transmission & Permissions

All model calls go from the local server (or scripts) to `api.fireworks.ai` (`/inference/v1/chat/completions`) with your `NEXUS_API_KEY`; there is no analytics or other telemetry. Uploaded snapshots are held only in the server's in-memory LRU (16 items, 10-minute TTL). What leaves your machine depends on the workflow:

| Workflow | What is sent to Fireworks | Notes |
|---|---|---|
| Reader (`/`), Voice, Chrome extension | Selected paragraph text/excerpts, term, voice transcript, active paragraph, existing diagram metadata | No screen capture. Voice input uses the browser's `SpeechRecognition` API (which may use the browser vendor's speech service); only the resulting transcript is sent to the local server. |
| Web Screen Studio (`/screen`) | JPEG of the chosen screen share / demo scene / circled region (with ink if enabled) + optional prompt | Live share frames stay in the browser until you run a swarm; nothing is auto-uploaded. "Capture Mac" calls macOS `/usr/sbin/screencapture` on the active display and stores the snapshot locally until a swarm sends it. |
| Native overlay — Explain Screen / Circle / Ink | Screen JPEG + on-device Vision OCR text + free-zone rectangles; for Circle/Ink, the cropped region with composited ink PNG + OCR text | Capture excludes Honeycomb's own overlay. OCR runs locally first; the screenshot and OCR text are then sent to Nexus vision agents. |
| Native overlay — Live Watch | Full-screen JPEG + OCR text/free zones, automatically whenever OCR text changes by ≥0.28 Jaccard difference (checked every 2.5 s) | **Live Watch can send screen content without a per-change keypress**; turn it off when viewing sensitive content. |
| Native overlay — Autopilot | Screen JPEG + OCR text + goal + prior step history | If Accessibility is granted, the local `CGEvent` actuator performs clicks/scrolls; no extra data leaves the machine. |
| Native overlay — Canvas v1 follow-ups (`HONEYCOMB_CANVAS=1`) | Bounded text-only prior context (answer, part IDs, active control values, source refs, current source block text) for the session; no fresh screenshot | Images/crops/snapshots are rejected on the follow-up branch; context expires after 10 minutes and is dropped on Clear/Dismiss. Legacy follow-ups (`/api/swarm-deepen`) accept text only. |
| Source audit (`nexus_build_swarm.py`) | Contents of 6 listed repo source files (truncated to ~9,000 chars each, head+tail), 16 text scenarios, judge summary, plus one live macOS screen JPEG for the vision test | `swarm_eval_report.json` stores the vision test's text description (`app_context`), not the image. |
| `benchmark.py` | Terms and excerpts from `cases.json` + `proof_cases.json` | Results saved locally to `new-results.json`. |

---

## Intelligent Canvas & Simple Dock (opt-in rollout)

The Intelligent Canvas work (see [`docs/HONEYCOMB_INTELLIGENT_CANVAS.md`](docs/HONEYCOMB_INTELLIGENT_CANVAS.md)) ships **off by default** behind two independent server switches. With both off, the original dock, SSE event sequence, shortcuts, click-through, and movable dock behave exactly as before.

| Switch | Health capability | What it enables |
|---|---|---|
| `HONEYCOMB_SIMPLE_DOCK=1` | `"simple_dock": true` | One compact Lens dock (Circle to explain · Ask · More) replacing the legacy dock/HUD visually. All dock, native menu, shortcut and legacy button actions route through one shared dispatcher (`select`, `submit`, `explain_screen`, `draw`, `explain_drawing`, `tour`, `watch`, `stop`, `dismiss`, `clear`). With Canvas off it still runs on the existing region/scan engine. |
| `HONEYCOMB_CANVAS=1` | `"canvas_v1": true` | Negotiated Canvas v1 streaming path. A request opts in per request with `canvas_v: 1` and a fresh `request_id`; the server streams `scene_update` events (validated plan prefixes + compiled SVG variants, one final revision) followed by the existing `swarm_done`. |
| `HONEYCOMB_CANVAS_OFFLINE=1` | (no capability) | Local deterministic planning with no model call (offline replay/testing). |
| `HONEYCOMB_WARM_CONNECTION=1` | `"warm_connection": true` | Lens plan experiment: when Circle mode opens, the overlay asks `POST /api/lesson/warm` to open ONE idle connection to the lesson API (TCP+TLS only — no speculative capture or generation). Off = unchanged. |
| `HONEYCOMB_RELATIONSHIP_FIRST=1` | (no capability) | Lens plan experiment: the first streamed lesson record is the complete relationship (evidence + one visual drawing + every control parameter with a legal initial value); header, topics and extra prose move to later records. Off = unchanged. |

Compact lesson records: the v2 contract now also accepts a `partition` element (`items`, `itemLabel`, `groupLabel`, `groups: {param, start, choices}`) — one short record that the runtime expands into nodes, links and a value control (see `fixtures/canvas/lesson/flagship/cs_grouped_query_attention_compact.json`). Validation is shared by `lesson_contract.py` and `lesson_contract.js` via `fixtures/canvas/lesson/partition_cases.json`. Editorial focus (`?editorial=1` in `lesson_replay.html`) composes each focused step's drawing with the marks its control drives, even when those live in later beats.

### Draw the thing students are trying to understand (Lens learning plan)

See [`docs/LENS_LEARNING_PLAN.md`](docs/LENS_LEARNING_PLAN.md).

- **Expression vocabulary** (both contracts, shared `fixtures/canvas/lesson/expression_cases.json`): `sin`, `cos` (radians), `sqrt` (non-negative) and the constant `pi` are accepted alongside `min max abs floor ceil round`. Non-finite results (overflow, `sqrt` of a negative) raise `ExprError`/`LessonExprError` so the mark hides via the safe path — never `NaN` in geometry. `/api/health` advertises the vocabulary as `lesson_expr_funcs` / `lesson_expr_consts` when `canvas_v2` is on, and the planner prompt advertises the same list.
- **Elements**: `sequence` gains a bounded `dim` index list (≤12, discarded-range de-emphasis, shared `sequence_cases.json`); `path` gains `style: "solid" | "dashed"` and paths in one beat now share one coordinate scene (so a hydrogen bond sits between its two molecules and both stay in view while one rotates, including in the composed Editorial Try-it view).
- **Hand-authored demonstrations** (Editorial replay): `fixtures/canvas/lesson/flagship/wave_interference.json` (phase slider in turns; sum amplitude 2, √2, 0 at 0, ¼, ½ turn; half-amplitude follow-up), `binary_search_demo.json` (sorted vs unsorted, midpoint and discarded interval), `english_dramatic_irony.json` (two viewpoints; aside vs spoken aloud). Fixed copies of the saved review lessons that had fixture defects live in `fixtures/canvas/lesson/review/` (`comp-07`, `math-10`, `lite-05`); the `render-review/` captures are untouched.
- **Planner**: chooses a representation by relationship (changing function → plot, ordered elimination → sequence, differing knowledge → viewpoints, shared resources → partition, genuine network → node + link; network-is-wrong counterexample tests). Relationship-first (`HONEYCOMB_RELATIONSHIP_FIRST=1`) additionally requires a complete opening example with legal initial values, an experiment bound to the same objects, labeled illustrative values and a recoverable source setting.
- **Evaluation**: `python3 lesson_eval.py --offline` reports baseline / runtime-only replay / fresh planner separately (deterministic 3×); `python3 lesson_eval.py --prompts --live --runs 3` runs the same 12 prompts against the configured provider and reports failed attempts, representation, visible effect, correctness, latency and tokens. Held-out transfer prompts stay sealed until the design is fixed.
- **Replay checks** (headless Chrome; WebKit via `safaridriver` when Safari's Develop → *Allow Remote Automation* is enabled — the harness falls back to Chrome with a one-line reason):

```sh
python3 -m unittest discover -s tests/canvas/replay -p 'test_*.py'
python3 tests/canvas/replay/replay_checks.py --fixture wave_interference --editorial
python3 tests/canvas/replay/replay_checks.py --fixture-file fixtures/canvas/lesson/review/lite-05.json --editorial
python3 tests/canvas/replay/replay_checks.py --matrix --jobs 6 --json /tmp/replay-matrix.json   # 18 cases × light/dark/dense × 320/448 × default/editorial
```

  The matrix prefers `fixtures/canvas/lesson/review/<name>.json` when present (`--originals` uses the raw captures), checks the dense surface's compact pin and its "Open lesson" expansion, compares return-to-start by content (frame shifts with identical content are warnings), and splits results by mode: Editorial is the rollout gate, default mode is the legacy control. Current result on headless Chrome (WebKit not enabled): **212/216** — Editorial 108/108; default 104/108, where the only failures are the old non-compact `cs_grouped_query_attention.json` in legacy single-beat ink (its KV row lives in later beats, so `kv` changes only the readouts; Editorial and the compact fixture pass in both modes). Native timing, the child-appeal and college-learning pilots, and the release decision remain manual steps in the plan.

Capabilities are advertised on `GET /api/health` **only when enabled**; the overlay fetches health at boot (1.5 s timeout) and keeps the existing controls if health is unavailable or a switch is off.

### Launch with a fresh unused port

The launcher reuses any healthy server already on the chosen port, which can hide flag changes. Verify the port is free and start both features together:

```sh
HONEYCOMB_PORT=8876 HONEYCOMB_SIMPLE_DOCK=1 HONEYCOMB_CANVAS=1 ./launch_lens.sh
```

Equivalent flags: `./launch_lens.sh --port 8876 --simple-dock --canvas` (see `./launch_lens.sh --help`). Check capabilities:

```sh
curl -s http://127.0.0.1:8876/api/health
# {"ok": true, ..., "simple_dock": true, "canvas_v1": true}
```

### Canvas v1 request/response contract (integration)

- **Routes are unchanged**: the negotiated path rides the existing guarded `POST /api/explain-region` (legacy alias `/api/swarm-region`; adds `ocr_blocks` for the authorized crop blocks; original fields preserved) and `POST /api/explain-screen` (legacy alias `/api/swarm-screen`; full-screen blocks resolved from the existing `/api/screen-snapshot` store). Legacy requests without `canvas_v: 1` still get the old events.
- **Request gating**: Canvas is used only when `HONEYCOMB_CANVAS=1`, `canvas_v` is exactly `1`, and `request_id` is a non-empty string (≤128 chars) not seen before (`400 INVALID_REQUEST_ID`, `409 DUPLICATE_REQUEST_ID`). Local geometry/placement stays client-side and is never sent to the model.
- **SSE sequence**: `scene_update {v, request_id, scene_id, rev, final, plan, variants}` with strictly increasing revs, validated prefixes, coalesced redundant frames, the first useful sentence as soon as it validates, exactly one `final: true` revision, then one `swarm_done`. Transport closes once. Errors emit one `error` event and close; invalid final drawings fall back to the validated sentence or a recovery prompt. No legacy `quick_object`/`diagram_card` is emitted for a canvas-owned explanation.
- **Follow-ups**: after a finalized canvas answer the server keeps bounded prior context (answer, part IDs, controls, source refs, source snapshot, TTL 10 min) per `session_id`. `POST /api/explain-screen` with `canvas_v: 1`, `followup: true`, `session_id`, `question` and optional current `blocks` / `controls` runs a separately validated **text-only** branch (images/crops/snapshots rejected with `400 INVALID_FOLLOWUP`). Missing/expired/foreign context is rejected (`CONTEXT_MISSING` / `CONTEXT_EXPIRED`). Short follow-ups ("Which line puts it back?") are answered locally with no model call; if the source moved, the answer points at the new block or drops the anchor. Legacy follow-ups use `/api/swarm-deepen` with bounded explanation text only — images and raw OCR are rejected there (`400 TEXT_ONLY`).
- **Static assets** (exact allowlisted GET routes): `/lens_dock.js`, `/lens_dock.css`, `/canvas_contract.js`, `/canvas_layout.js`, `/canvas_runtime.js`, `/canvas.css` (404 JSON if a file is absent; correct MIME types; host/origin guards unchanged).

### Modules

| Module | Role |
|---|---|
| `canvas_contract.py` / `canvas_contract.js` | Versioned v1 contract: source blocks, teaching plans, prefixes, `scene_update` envelopes (mirrored rules in Python and JS). |
| `canvas_planner.py` | Bounded planning context, intent/anchor selection, local deterministic planning, streaming model client (`RichNexusPlanClient`), follow-up context bounds and staleness checks (`stream_plan`). |
| `canvas_render.py` / `canvas_shapes.py` | Trusted local SVG compilation of validated plans into compact/wide/pin/answer variants (`compile_variants`). |
| `canvas_layout.js` | Pure deterministic placement solver (`solveLayout`) — loaded by the overlay when present; the runtime falls back to a host-provided rect. |
| `canvas_runtime.js` / `canvas.css` | Client scene state, reconciliation by ID, step/swap/row controls, sanitizer, placement adapters (`createCanvas`). |
| `lens_dock.js` / `lens_dock.css` | P0 simple dock presentation + `dispatch` of the ten actions (`createDock`). |
| `swarm_engine.py` | `stream_canvas(context, emit, client=...)` — the ordered Canvas SSE stream. |
| `overlay.html` | Boot health check, shared action dispatcher, session state, canvas adapters/highlights, native bridge routing, watch-tick request IDs and cancellation. |

### Roll back

1. Unset `HONEYCOMB_SIMPLE_DOCK` and/or `HONEYCOMB_CANVAS` (or restart without the flags) on the server that owns the port.
2. Reload Lens (`⌘R` in the overlay / relaunch). `GET /api/health` should no longer list the disabled capability.
3. With both flags off, verify the original dock, legacy SSE events, shortcuts and click-through. Clients that send no `canvas_v` never enter the new path, even with the switch on.

### Test commands

```sh
python3 -m unittest discover -q
python3 -m unittest -q test_canvas_integration
python3 -m unittest -q test_lesson_contract test_lesson_planner test_lesson_integration
python3 -m unittest -q test_server.ServerTest.test_screen_endpoints_privacy test_server.ServerTest.test_http_origin_and_host_enforcement
node --test tests/canvas/*.test.mjs
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval
python3 lesson_eval.py --offline      # Canvas v2 transfer + scalability; rewrites lesson_eval_report.json
python3 -m unittest discover -s tests/canvas/replay -p 'test_*.py'
python3 tests/canvas/replay/replay_checks.py --matrix --jobs 6 --json /tmp/replay-matrix.json
bash -n launch_lens.sh && ./launch_lens.sh --help
```

All Python tests are offline (stdlib only; fake/injected model clients; no key or network). The overlay inline script can be syntax-checked by extracting the `<script>` block and running `node --check`.

## Generative Diagrams (Canvas v2, opt-in)

Circle something you're stuck on and a tutor starts drawing beside it (see [`docs/LENS_GENERATIVE_DIAGRAMS.md`](docs/LENS_GENERATIVE_DIAGRAMS.md)). The model streams **teaching beats** as NDJSON records; Python validates each closed record and streams cumulative `lesson_update` snapshots, and WebKit (`lesson_runtime.js`) composes them into SVG with local, checked interactions (select, step, drag, value). A blank circle is a full teach request, never a quiet summary.

| Switch | Health capability | What it enables |
|---|---|---|
| `HONEYCOMB_CANVAS_V2=1` (`--canvas-v2`) | `"canvas_v2": true` | Requests with `canvas_v: 2` and a fresh `request_id` on the same guarded `/api/explain-region` / `/api/explain-screen` routes (legacy aliases `/api/swarm-region` / `/api/swarm-screen`). Takes precedence over v1 in the overlay when both are advertised. |
| `HONEYCOMB_CANVAS_OFFLINE=1` (`--offline-canvas`) | `"offline": true` | Deterministic local lessons with no model call (also enables v2 and v1). |
| `HONEYCOMB_PROVIDER=modal` (default, `--modal`) | `"provider": "modal"` | Routes every model call to the Modal endpoint in `~/.config/honeycomb/modal.json` instead of Fireworks Nexus. |

```sh
HONEYCOMB_PORT=8877 ./launch_lens.sh --simple-dock --canvas-v2          # live (Nexus)
HONEYCOMB_PORT=8878 ./launch_lens.sh --simple-dock --canvas-v2 --modal  # live (Modal dev)
HONEYCOMB_PORT=8879 ./launch_lens.sh --simple-dock --offline-canvas     # no model calls
```

- **SSE sequence**: `lesson_update {v: 2, request_id, lesson_id, rev, phase, final, lesson}` with strictly increasing revs (`preview` → `partial` → one `final: true` revision, `complete` or `partial`), then one `swarm_done` (`mode: "lesson"`).
- **What the model sees**: OCR text inside the authorized crop only. The crop image itself is attached only when the circle holds no readable text or carries user ink. A dropped connection (Stop, Clear, a Space switch, a superseding request) stops the upstream generation.
- **Modules**: `lesson_contract.py` / `lesson_contract.js` (mirrored schema + expression DSL), `lesson_planner.py` (context, prompt, NDJSON streaming, offline lessons), `swarm_engine.stream_lesson_canvas`, `lesson_runtime.js` + `lesson.css`, `lesson_eval.py`, fixtures in `fixtures/canvas/lesson/`.
- **Roll back**: unset `HONEYCOMB_CANVAS_V2` and restart the server that owns the port; Canvas v1 and the legacy paths are unchanged.

---

## Honest Limits & Permissions (Buildathon Rule 8)

- **macOS Native Overlay** requires **Screen Recording** permission (`CGPreflightScreenCaptureAccess`) to capture live apps via `ScreenCaptureKit`.
- **OS-level Computer-Use clicking/scrolling** across other macOS apps requires **Accessibility** permission (`AXIsProcessTrusted`); without it, Autopilot automatically and safely runs in **Visual Spotlight Guided Tour** mode without bypassing any OS permission check.
- **Autonomous OS clicks** run on the live native desktop for this demo; an isolated VM such as Cua Spaces is the planned future production safety path for untrusted autonomous clicks.
- **Cross-platform judges** on Linux/Windows (or macOS without running Swift) can use the full **Web Screen-Swarm & Paint Studio** at `http://127.0.0.1:8765/screen` with `getDisplayMedia` screen sharing or the 3 built-in HD demo scenes.
- Fireworks defaults to Nexus Auto. Start v2 with `./launch_lens.sh --canvas-v2 --simple-dock --nexus-model auto`. To pin just the lesson planner, replace `auto` with a Fireworks model ID such as `accounts/fireworks/models/glm-5p3-flash`, or set `HONEYCOMB_NEXUS_MODEL`. Use a fresh port when switching models. The health response reports `lesson_model`. Modal keeps its own configured model.

---

## Buildathon Demo Video Outline (`what-to-submit`)

1. **01 The problem**: Engineers and researchers spend hours reading dense PDFs, codebases, and specs with huge empty margins — switching tabs to ask a text-only chat breaks flow.
2. **02 Your walkthrough**: Show how Honeycomb Lens combines native macOS `ScreenCaptureKit` + Apple `Vision` OCR + a **2-wave 10–12 agent Fireworks Nexus `model="auto"` multimodal swarm** + a microsecond Python SVG compiler, plus how our **26-agent Nexus Code Audit Swarm** (`nexus_build_swarm.py`) caught real Swift `CGEvent` and SSE bugs during the build.
3. **03 A working demo**: Launch `./launch_lens.sh` over a real PDF/VS Code window (or open `/screen`), hit **⚡ Explain Screen** (watch 10 parallel agents paint ink brackets & isometric diagrams), draw a freehand red circle with **✎ Paint Ink → Ask About Ink**, and click **▶ Autopilot** to watch the swarm cursor guide through the screen.
4. **04 Your favorite Nexus feature**: *"My favorite feature about Fireworks Nexus is `model="auto"` routing our 10-to-26-agent multimodal vision and strict-JSON swarms across ultra-fast open-weight models like DeepSeek and GLM with zero rate limits—turning 10+ seconds of sequential reasoning into a fast live desktop paint layer."*
