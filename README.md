# Honeycomb Lens — Screen-Reading, Screen-Painting & Computer-Use Fireworks Nexus Swarm

**Built for the Fireworks Ultra-Fast Buildathon (Indie Track · Nexus Auto Open-Weights Only).**

> **180-char Project Overview:**
> Honeycomb reads any live screen with Apple Vision + a parallel Fireworks Nexus `model="auto"` multimodal swarm, then paints interactive isometric diagrams & ink over empty space.

Honeycomb Lens turns **any live app on your desktop** (Preview PDFs, arXiv papers, VS Code, Safari, Keynote, YouTube, Terminal) into an interactive, quiet visual workspace:
1. **Reads your live screen** (`ScreenCaptureKit` excluding its own overlay window + on-device Apple `Vision` OCR + local negative-space map + **Fireworks Nexus `model="auto"` Multimodal Vision**).
2. **Unleashes a parallel Fireworks Nexus `model="auto"` Swarm** (10–12 concurrent open-weight agents across 2 waves over a 32-socket keep-alive HTTPS pool; the server pre-warms 16 sockets at startup) that streams real-time SSE telemetry while planning architectural ink markup, pitfall/insight pins, interactive 4-tone isometric diagrams, and critic takeaways.
3. **Paints directly onto your desktop** via a native **Swift 6 transparent click-through overlay** (`macos/HoneycombOverlay.swift`): animated brackets/underlines, curved Bezier leader arrows, **Circle-to-Explain** lasso, **Freehand Screen Ink** ("Ask Swarm About Ink" composites your hand-drawn circles/arrows onto the screen for Nexus Vision), **Pure Floating 4-Tone Isometric 3D Objects** (`render.pure_object_svg` — borderless transparent desktop sculptures with hover-only micro-controls and frosted-dark spatial captions), **Real-Time Streaming Quick-Explain Objects** with progressive `rig_frame → rig_step` SVG assembly, an **Active Computer-Use Autopilot** cursor, and **Live macOS HiDPI/4K resolution auto-scaling** (`didChangeScreenParametersNotification`, `--ui-scale`, `HONEYCOMB_SCREEN=LG` display pinning).

---

## Quickstart (Zero `pip install`, Pure Python 3 Stdlib + Native Swift 6)

1. Put your Fireworks Nexus key in `.env` (gitignored) or export `NEXUS_API_KEY`:
   ```bash
   echo 'NEXUS_API_KEY=your_nexus_key_here' > .env
   ```

2. **Hero Mode — Native macOS Transparent Desktop Overlay** (floats over ANY app with click-through & global hotkeys):
   ```bash
   ./launch_overlay.sh
   ```
   - `⌘⇧H` — **⚡ Swarm Screen** (reads active display + paints ink, insight pins & isometric diagrams)
   - `⌘⇧A` — **▶ Autopilot Tour** (3-step computer-use guided tour with animated swarm cursor)
   - `⌘⇧L` — **◯ Circle to Explain** (lasso any equation, chart, or code block on screen)
   - `⌘⇧P` — **✎ Paint Ink** (draw on screen in 4 inks, then click **⚡ Ask Swarm About Ink**)
   - `⌘⇧X` — **✕ Clear All Paint**
   - Menu bar `⬡ Honeycomb` also offers **Toggle Live Watch** (auto-scans when on-screen text changes — see Data Transmission below) and **Enable OS Computer-Use (Accessibility…)**.

3. **Cross-Platform Web Studio (macOS / Linux / Windows — for Judges & Browser Testing)**:
   ```bash
   python3 server.py
   ```
   - **http://127.0.0.1:8765/screen** — Live **Screen-Swarm & Paint Studio** (`getDisplayMedia` live screen share, 1-click Mac capture, or 3 built-in HD demo scenes: *FlashAttention Paper*, *VS Code Cache Race*, *Heat Pump Spec* + live parallel worker telemetry rail).
   - **http://127.0.0.1:8765** — Interactive Tufte Negative-Space Marginalia Reader + Voice Companion + Live Raw-SVG vs Honeycomb Race.
   - **http://127.0.0.1:8765/gallery** — Offline gallery of rich isometric benchtop rigs & 56 benchmark cases.

4. **Chrome Extension (Any Webpage — Wikipedia, arXiv, Substack, MDN)**:
   - Keep `python3 server.py` running on `127.0.0.1:8765`, open `chrome://extensions` → **Developer mode** → **Load unpacked** → select `extension/`.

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
| `macos/HoneycombOverlay.swift` + `launch_overlay.sh` | **Native macOS Swift 6 Transparent Desktop Overlay**: multi-monitor `ScreenCaptureKit` capture (excluding self while staying visible to QuickTime/Loom screen recordings via `sharingType = .readOnly`), on-device Apple `Vision` OCR, local 24×14 negative-space grid, ink PNG compositing, ~33 Hz click-through `NSWindow` + `WKWebView`, Carbon global hotkeys, Live Watch OCR diffing, and `CGEvent` computer-use actuator (when Accessibility is granted). |
| `overlay.html` + `screen.html` | **4-Layer Painting Canvas & Live Telemetry UI**: architectural SVG ink/brackets/curved Bezier leader arrows, freehand ink & lasso `<canvas>`, draggable interactive 4-tone isometric cards, animated Autopilot cursor, and live parallel worker telemetry HUD. |
| `nexus_build_swarm.py` | **26-Agent Fireworks Nexus Audit & Stress-Benchmark Swarm**: audits Honeycomb's own Python/Swift/JS files in parallel (catching real bugs such as `CGEvent` cursor positioning & SSE error handling), stress-tests 16 diagram scenarios + live screen vision, and writes `swarm_eval_report.json`. |
| `render.py` + `iso_bench.py` + `iso_rigs_extra.py` + `svg_lint.py` | **Zero-Dependency Microsecond SVG Compiler & 8-Rule Quality Gate**: compiles 6 4-tone isometric benchtop rigs + classic layouts locally with 0 `svg_lint` violations in the saved stress run, plus `pure_object_svg` for borderless floating 3D sculptures and progressive `rig_frame → rig_step` streaming assembly. |
| `server.py` + `decision.py` + `reader.html` + `extension/` | Pure stdlib `ThreadingHTTPServer` with thread-safe chunked SSE streaming, 2-stage negative-space decision model, Tufte reader, voice companion, and MV3 Chrome extension. |

---

## Saved Benchmark Evidence & Verification

Run offline tests and live benchmarks yourself:
```bash
python3 -m unittest -v                  # offline unit tests (test_doe.py + test_swarm.py; no API key needed)
python3 nexus_build_swarm.py            # 26-agent live Fireworks Nexus model="auto" audit + stress swarm
python3 benchmark.py > new-results.json # 56-case live Fireworks Nexus model="auto" benchmark
```

The table below reports only what is stored in the committed result files. Timing definitions matter:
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
| Native overlay — Swarm Screen / Circle / Ink | Screen JPEG + on-device Vision OCR text + free-zone rectangles; for Circle/Ink, the cropped region with composited ink PNG + OCR text | Capture excludes Honeycomb's own overlay. OCR runs locally first; the screenshot and OCR text are then sent to Nexus vision agents. |
| Native overlay — Live Watch | Full-screen JPEG + OCR text/free zones, automatically whenever OCR text changes by ≥0.28 Jaccard difference (checked every 2.5 s) | **Live Watch can send screen content without a per-change keypress**; turn it off when viewing sensitive content. |
| Native overlay — Autopilot | Screen JPEG + OCR text + goal + prior step history | If Accessibility is granted, the local `CGEvent` actuator performs clicks/scrolls; no extra data leaves the machine. |
| Source audit (`nexus_build_swarm.py`) | Contents of 6 listed repo source files (truncated to ~9,000 chars each, head+tail), 16 text scenarios, judge summary, plus one live macOS screen JPEG for the vision test | `swarm_eval_report.json` stores the vision test's text description (`app_context`), not the image. |
| `benchmark.py` | Terms and excerpts from `cases.json` + `proof_cases.json` | Results saved locally to `new-results.json`. |

---

## Honest Limits & Permissions (Buildathon Rule 8)

- **macOS Native Overlay** requires **Screen Recording** permission (`CGPreflightScreenCaptureAccess`) to capture live apps via `ScreenCaptureKit`.
- **OS-level Computer-Use clicking/scrolling** across other macOS apps requires **Accessibility** permission (`AXIsProcessTrusted`); without it, Autopilot automatically and safely runs in **Visual Spotlight Guided Tour** mode without bypassing any OS permission check.
- **Autonomous OS clicks** run on the live native desktop for this demo; an isolated VM such as Cua Spaces is the planned future production safety path for untrusted autonomous clicks.
- **Cross-platform judges** on Linux/Windows (or macOS without running Swift) can use the full **Web Screen-Swarm & Paint Studio** at `http://127.0.0.1:8765/screen` with `getDisplayMedia` screen sharing or the 3 built-in HD demo scenes.
- All runtime LLM & Vision calls strictly use `model="auto"` and `reasoning_effort="none"` on Fireworks Nexus (open-weights only).

---

## Buildathon Demo Video Outline (`what-to-submit`)

1. **01 The problem**: Engineers and researchers spend hours reading dense PDFs, codebases, and specs with huge empty margins — switching tabs to ask a text-only chat breaks flow.
2. **02 Your walkthrough**: Show how Honeycomb Lens combines native macOS `ScreenCaptureKit` + Apple `Vision` OCR + a **2-wave 10–12 agent Fireworks Nexus `model="auto"` multimodal swarm** + a microsecond Python SVG compiler, plus how our **26-agent Nexus Code Audit Swarm** (`nexus_build_swarm.py`) caught real Swift `CGEvent` and SSE bugs during the build.
3. **03 A working demo**: Launch `./launch_overlay.sh` over a real PDF/VS Code window (or open `/screen`), hit **⚡ Swarm Screen** (watch 10 parallel agents paint ink brackets & isometric diagrams), draw a freehand red circle with **✎ Paint Ink → Ask Swarm About Ink**, and click **▶ Autopilot** to watch the swarm cursor guide through the screen.
4. **04 Your favorite Nexus feature**: *"My favorite feature about Fireworks Nexus is `model="auto"` routing our 10-to-26-agent multimodal vision and strict-JSON swarms across ultra-fast open-weight models like DeepSeek and GLM with zero rate limits—turning 10+ seconds of sequential reasoning into a fast live desktop paint layer."*
