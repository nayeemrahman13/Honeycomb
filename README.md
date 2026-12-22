# Honeycomb — Voice + Negative-Space Interactive Marginalia

Honeycomb turns the empty negative space beside technical articles into interactive diagrams using a **2-stage Decision Model**, **hands-free voice control**, a **Modal-hosted LLM**, and a **zero-dependency Python SVG compiler**.

Instead of asking the LLM to write full SVG markup, Honeycomb requests a small JSON diagram plan and compiles it to interactive SVG locally.

---

## Quickstart (Zero `pip install`, Pure Python 3 Stdlib)

1. Export the base URL and served model name of your Modal deployment:
   ```bash
   export MODAL_LLM_BASE_URL=https://your-modal-app.modal.run
   export MODAL_LLM_MODEL=your-served-model-name
   ```
2. Launch the live Marginalia Reader & API server:
   ```bash
   python3 server.py
   ```
3. Open **http://127.0.0.1:8765** (interactive marginalia reader + voice companion + Live Raw-vs-Honeycomb race) or **http://127.0.0.1:8765/gallery** (all 10 rich isometric topics + 56 benchmark cases).

The base URL may include a path prefix and an optional trailing `/v1`; do not include `/chat/completions`. HTTPS is required except for loopback HTTP endpoints at `127.0.0.1`, `[::1]`, or `localhost`. If the endpoint expects Bearer authentication, set `MODAL_LLM_API_KEY` in the server environment; otherwise leave it unset. The endpoint must support OpenAI-compatible chat completions, SSE streaming, and `response_format.type="json_schema"` (as provided by vLLM structured outputs). The health endpoint checks configuration without contacting Modal.

---

## Chrome Extension (Any Webpage — Wikipedia, arXiv, Substack, MDN)

1. Keep `python3 server.py` running locally on `127.0.0.1:8765`.
2. Open `chrome://extensions`, enable **Developer mode**, click **Load unpacked**, and select the `extension/` folder.
3. Copy Honeycomb's extension ID. Generate a unique pairing token with `python3 -c 'import secrets; print(secrets.token_urlsafe(32))'`. Restart the server with `HONEYCOMB_EXTENSION_ID` and `HONEYCOMB_EXTENSION_TOKEN` set in its environment, then save the same token in the extension popup. The built-in reader does not need pairing; the server only binds to loopback.
4. Visit any article, click the Honeycomb icon → **Illustrate Negative Space** (or highlight any phrase / use the floating Voice Push-to-Talk pill).

Article text, selections and voice transcripts are sent to the configured Modal endpoint when generating a diagram. Chrome's speech recognition may also use a remote service.

---

## Architecture

| Module | Role |
|---|---|
| `decision.py` | **2-Stage Decision Model**: Stage 1 scores up to 200 paragraphs and allocates non-overlapping negative-space slots; Stage 2 selects concepts, generates diagrams concurrently, and resolves voice locally for controls or through Modal for diagrams. |
| `doe_nexus.py` / `rich_nexus.py` / `nexus_transport.py` | Shared bounded keep-alive transport, Modal chat completions, structured JSON output, and a local Boolean short-circuit fast path. |
| `render.py` + `iso_bench.py` + `iso_rigs_extra.py` | Zero-`ElementTree`, zero-`re` pure-Python SVG compiler with 6 4-tone isometric benchtop rigs (`MECHANISM` cutaway rotor, thermal reversible `CYCLE`, `STATES` dial-gauge telemetry console, `WAVE` interferometer with `0°–180°` phase control, `CIRCUIT` induction/coil bench, `STACK` layered compute rig) + 5 classic layouts (`FLOW`, `COMPARE`, `BRANCH`, `CYCLE`, `PARTS`). |
| `svg_lint.py` | Zero-dependency 8-rule SVG quality gate (XML well-formedness, viewBox/bounds, a11y, security, font floor). |
| `server.py` + `reader.html` | Stdlib `ThreadingHTTPServer` with live SSE `/api/stream-explain`, `/api/analyze-page`, `/api/voice`, and `/api/race` + Edward Tufte negative-space reader with Web Speech voice & Emil Design-Eng micro-interactions. |
| `extension/` | Manifest V3 Chrome extension with Shadow DOM isolation, background fetch proxy, negative-space injection, highlight-to-explain, and voice push-to-talk. |

---

## Reproducible Benchmarks & Verification

```bash
python3 -m unittest -v                  # Offline tests
python3 benchmark.py > new-results.json # 56-case live benchmark using the configured Modal model
python3 benchmark.py heldout_cases.json # Separate evaluation cases; layout checked automatically
python3 rich_nexus.py > rich-results.json # 10 rich everyday/science topics on the configured model
python3 studio.py                       # Regenerate offline gallery.html
```

| Metric | Baseline (`results.json`) | Historical Honeycomb run | Improvement |
|---|---:|---:|---:|
| **56-case cold batch wall-clock** | 62.25 s | **1.93 s** (0 errors, 0 429s) | **32.2× faster** |
| **Layout matches (original corpus)** | 53/56 | 56/56 | +3 matches |
| **Classic SVG compile (uncached / cached)** | 85.10 µs | **15.74 µs / 0.085 µs** | **5.4× / 1,001× faster** |
| **4-tone isometric rig compile** | — | **4.0–8.8 µs** per rig (**33.7 µs** full SVG) | ~30,000 rigs/sec |
| **Cached diagram repeat (`repeat_ms`)** | 0.250 ms | **0.0021 ms** | **122× faster** |
| **10 rich everyday topics (concurrent)** | — | **2.39 s total** (10/10 valid) | ~4.2 rich rigs/sec |
| **SVG quality gate (`svg_lint.py`)** | — | **45/45 live SVGs pass (0 violations)** | 100% clean |

The figures above are historical; rerun for current measurements. The harness does not automatically score factual accuracy. For a manual factual check, read each response against its case's `check` reference and source excerpt, and count a pass only if it includes the expected facts without contradictory or unsupported claims. Report the number of passes and the corpus used, separately from layout accuracy.
