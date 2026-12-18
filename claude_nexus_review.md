# Honeycomb Lens — 6-Way Parallel Deep Review via Claude Code on Fireworks Nexus

- **Total wall time:** 234.6s across 6 parallel Claude Code (`model: auto[1m]`) sessions


---

## Part 1 — Swarm Engine & Nexus Client (210.8s, exit=0)


# Code review: `swarm_engine.py`, `doe_nexus.py`, `rich_nexus.py`, `test_swarm.py`

I read all four files line by line. I also checked the code that uses them: the SSE emitter in `server.py:933-962`, the event handlers in `overlay.html` and `screen.html`, and the OCR Y-flip in `macos/HoneycombOverlay.swift:97`, which is correct. I could not run the tests because the command needed approval, so everything below comes from reading the code.

**Bottom line:** the `model="auto"` + `reasoning_effort="none"` rule is followed everywhere, but no test checks it. The biggest problems are in error handling and the shared connection pool. Right now a single bad model response can take down an entire swarm. After an idle period, every request may fail.

---

## P0: Blockers

### P0-1. If one rig's plan fails validation, the whole swarm fails
- **Where:** `swarm_engine.py:941-956`. `run_agent` only catches errors raised by `fn()`. The steps after it run outside that try: `validate_rich_plan` and `_compile_and_lint` at `:1217-1220`, `:1465-1466`, `:1513-1514`, `:1600-1601` and `:1771-1772`.
- **What happens:** the error comes back out through `fut.result()` (`:1278`, `:1541-1542`, `:1628`) or is raised directly (autopilot, `:1771`). That aborts the whole pipeline:
  - `swarm_done` is never sent. The server sends a bare `error` event instead.
  - The rig's `agent_done` event has already said `status:"ok"`.
  - Cards from the other workers still arrive, because the executor waits for them on exit. The UI ends up with half the cards and an error.
- **Likely trigger:** `rich_nexus.py:179-183` raises when a gauge's `values` count doesn't match the number of items. The schema allows 3-4 of each independently (`rich_nexus.py:74-75` and `:90-91`), so a 3-vs-4 mismatch is easy to produce and the schema can't block it.
- **Fix:**
  - Move validation and compiling into the function passed to `run_agent`, so any error becomes a per-agent `status:"error"`.
  - In `validate_rich_plan`, drop a mismatched gauge instead of raising: `if len(vals) != n_items: continue`.
  - Wrap each pipeline body in `try/finally` so `swarm_done` is always sent, with an `"error"` field when something failed.

### P0-2. A critic's enrichment is lost if it arrives before its card
- **Where:** `swarm_engine.py:1274-1275`. The rig and the critic for each target run in parallel.
- **What happens:** the critic is much faster (`max_tokens=220` vs 540, plus SVG rendering for the rig), so `card_enrichment` usually arrives first (`:1269`). Both clients then ignore it, because the card doesn't exist yet:
  - `overlay.html:1159-1160`: `const rec = state.cards.get(ev.card_id); if (!rec) return;`
  - `screen.html:963-964`: same check.
- **Result:** in normal use, the takeaway and "watch out" panel will rarely show.
- **Fix (server side, preferred):** have `_build_rig` wait on the critic's future and include `enrichment` in the `diagram_card` payload, or send `card_enrichment` only after the card has gone out.
- **Fix (client side):** store early enrichments in a `pendingEnrichment` map keyed by `card_id`, and apply them inside `addDiagramCard`.

### P0-3. After an idle period, dead keep-alive connections can fail both attempts
- **Where:** `swarm_engine.py:832-847`. The same pattern is in `doe_nexus.py:253-268` and `rich_nexus.py:256-271`.
- **What happens:**
  - The server prewarms 16 connections at startup (`server.py:1154`).
  - Once the remote end's keep-alive timeout passes, all of them are dead. Because the pool is LIFO, each attempt pulls another dead connection.
  - Each attempt fails quickly with `RemoteDisconnected`. With only 2 attempts, both hit dead sockets.
  - So the first swarm after the user steps away likely fails every wave-1 agent, and the next one can fail too.
- **Fix:**
  - On a retry, always open a fresh connection: `conn = self._pool.get_nowait() if attempt == 0 else self._new_conn()`.
  - Stamp each pooled connection with its last-use time (`conn._hc_t = time.monotonic()`) and discard any that have been idle longer than about 20 s when taking them from the pool.
  - Put the shared `_post` in one place; it's currently copied three times.

---

## P1: High

### Thread safety, pool, retry and timeouts
1. **Timeouts are retried, and the retry resends the POST.**
   - `swarm_engine.py:841-847`. `socket.timeout` is an `OSError`, so a 28 s timeout is retried for another 28 s. One agent can take about 56 s, and the two waves can add up to about 112 s.
   - The retried POST also runs (and is billed) a second time.
   - **Fix:** keep one deadline per call, don't retry `TimeoutError` or errors raised after the request was fully sent, and only retry connect-phase or `RemoteDisconnected` errors.
2. **429 responses are never retried.**
   - `:858-861` only retries 5xx.
   - Each request runs 4 to 10 agents at once, and concurrent requests multiply that (12 workers per request, all through one shared client), so rate limiting is likely.
   - **Fix:** retry 429 once, honoring `Retry-After` with jitter, and add a global `threading.BoundedSemaphore` (for example 24) in `_post`.
3. **`finish_reason` is not checked.**
   - `swarm_engine.py:883-887`. When a reply hits `max_tokens`, `content` is cut-off JSON and `json.loads` fails with a confusing `JSONDecodeError`. The critic (220 tokens) and region agents (260 to 360) are the most exposed.
   - `doe_nexus.py:314` and `rich_nexus.py:309` already check it.
   - **Fix:** `if choice.get("finish_reason") != "stop": raise ValueError(f"finish_reason={...}")`, and consider one retry with `max_tokens*1.5`.
4. **A disconnected client doesn't stop the swarm.**
   - `server.py:951-952` swallows `BrokenPipeError`, so all 8 to 14 LLM calls still run and are paid for.
   - **Fix:** have `emit` set a `threading.Event` when the write fails, and check it in `run_agent` before calling `fn()`.

### Coordinate clamping, OCR+Vision fusion and slot allocation
5. **OCR ids don't match between the prompt and the fusion step.**
   - `:1037` gives id-less blocks the id `f"o{len(ocr_lines)}"`, but `fuse_targets` only looks up blocks that have a real `id` (`:508`). Every concept from id-less OCR therefore drops to the hard-coded rectangle at `:532` (0.35, 0.3).
   - Generated ids can also collide with real ones like `"o1"`.
   - **Fix:** assign ids to `ocr_blocks` once, before both the digest and the fusion step.
6. **OCR concepts without a box beat vision targets that have one.**
   - At `:531-542`, a concept whose ids don't resolve still goes into `merged` first, with the fake rectangle. It then removes the matching vision target that had real coordinates (`:551`).
   - It's also labelled `"ocr"`, while grounded concepts are labelled `"ocr+vision"`. Those labels look reversed.
   - **Fix:** when `ids` is empty, borrow the rectangle from a matching vision target, or skip the concept and let vision win.
7. **`fuse_targets` doesn't guard bad OCR coordinates.**
   - `:520-523` calls `float(...)` directly on client data. A JSON `null` raises `TypeError` and kills the swarm after wave 1.
   - **Fix:** use `_clamp(...)` there, as the digest at `:1039-1042` already does.
8. **The last-resort slot placement can stack cards on top of each other.**
   - `:634-643` skips the overlap check against `placed`.
   - Example: `max_cards=5` with no free zones. Each fallback rail fits 2 cards (0.29 tall plus padding, in a 0.78 rail), so the 5th card gets `x=0.735, y=clamp(0.665)=0.55` and lands on the right-rail card at y ≈ 0.40 or 0.55.
   - **Fix:** either cap `max_cards` at 4 when no usable zones exist, or shrink `card_h` and pack more tightly. At minimum, run the overlap check and step y down until there's no collision.
9. **The region companion card overlaps the main card.**
   - `:1431`: `clamp(slot_main.y + 0.34, 0.08, 0.54)`. When `slot_main.y > ~0.20`, the companion is clamped to 0.54 while the main card covers `[y, y+0.30]`.
   - Example: anchor y = 0.5 gives main 0.48–0.78 and companion 0.54–0.82.
   - **Fix:** if `main.y + 0.34 + 0.28 > 0.86`, place the companion above (`main.y - 0.31`) or on the opposite side.
10. **Coordinates in other scales are not detected.**
    - `_clamp` maps everything above 1 to the edge. With `model="auto"` routing, the model behind the call can change, and some return pixels or a 0–1000 scale.
    - When that happens, every box, pin and cursor position piles up at the bottom-right corner (`:335-338`, `:1396-1397`, `:1728-1729`).
    - **Fix:** if any coordinate in a response is above 1.5, divide by 1000 (or by the snapshot's width/height, which `SnapshotStore` already holds but doesn't pass in).
11. **With no image, the vision agents make up coordinates.**
    - The server accepts OCR-only requests (`server.py:1029`), but `img_part=None` (`:1045`) still runs the Vision Scout, Ink Annotator and Pitfall Critic against "this live desktop screen" with no picture. They return invented boxes and free zones, and the slot allocator then trusts those zones.
    - **Fix:** skip these agents (or switch them to the OCR digest) when `img_part is None`.

### Tests
12. **`test_allocate_screen_slots_non_overlapping` never checks for overlap** (`test_swarm.py:183-194`).
    - Add a pairwise `assertFalse(se._rects_overlap(a, b, pad=0))`.
    - Add a 5-target, no-zone case. It should fail today because of item 8.
13. **There are no failure-path tests.** The fake client never raises, never returns bad data, and never reproduces the enrichment race.
    - Add a client that raises for one agent, one that returns a gauge/item count mismatch (this will reproduce P0-1), and a check that `swarm_done` is always the last event.

---

## P2: Polish

### Model compliance (`model="auto"`, `reasoning_effort="none"`)
- **Compliant everywhere:**
  - `swarm_engine.py:870-877`
  - `doe_nexus.py:300-310`
  - `rich_nexus.py:292-302`
  - There is no way to override either value, and every pipeline goes through `chat_json`.
- **Not tested:** `_FakeSwarmClient` replaces `chat_json` entirely, so the request payload is never checked. Add a test that patches `SwarmNexusClient._post`, captures `body_bytes`, and asserts `model == "auto"` and `reasoning_effort == "none"`. Do the same for `Nexus._post` and `RichNexus._post`.
- **Defensive parsing:** strip a leading `<think>…</think>` from `content` before `json.loads` at `:887`, in case a routed model ignores `reasoning_effort="none"`.

### SSE payload consistency
- **Cards don't all have the same fields:**
  - Region, deepen and autopilot cards don't include `index` or `lint_violations` (`:1468-1487`, `:1603-1622`, `:1774-1793`).
  - The region `card_enrichment` doesn't include `elapsed_ms` (`:1490`).
  - **Fix:** build every card with one `_card_payload()` helper.
- **Deepen rigs are reported as `wave: 1`** (`:1597`), while all other rigs are wave 2.
- **Navigator failure in autopilot:** if the navigator fails, no `cu_action` is sent. The default `action_plan` (`:1698-1708`) also has no `step_index`, yet a generic "Key Concept" card is still built. Send `cu_action` with `fallback: true`.
- **Raw free zones in `plan_ready`:** it sends the client's `local_free_zones` without normalizing them (`:1183`, `:1189`). Normalize them the same way vision zones are.
- **Success-only stats:** `summary()` counts only agents that succeeded (`:991`). Add `failed_agents` and `requested_agents`.
- **Unchecked pin colors:** region pin `color` isn't checked against the allowed set (`:1403`). `validate_ink_plan` does check it.
- **Untrimmed text:** `region_info` is used unchecked (`:1391`), so `why` (`:1471`) can be any length.
- **Long deepen titles:** `term` isn't trimmed (`:1568-1570`).

### Fusion and slots
- **Cap applied after sorting:** `fuse_targets` sorts by y and then caps (`:562-563`), so it keeps the top-most targets, not the best-grounded ones. Cap first, then sort.
- **Union boxes can cover the screen:** the union of `ocr_ids` (`:520-529`) has no limit. Ids that are far apart give a box spanning the whole screen. Reject boxes with area above about 0.25, or keep only the largest cluster.
- **Only a card's own target is avoided:** `allocate_screen_slots` only penalizes overlap with that card's own anchor (`:624`). Penalize overlap with every target anchor too.
- **Zone size thresholds don't match:** 0.12×0.16 at `:392` vs 0.16×0.20 at `:590`.
- **`None` coordinates:** `_clamp(None)` returns `lo` instead of the caller's default (`:330`). A `null` x becomes 0.0, the screen edge, instead of 0.3.
- **Autopilot cards can overlap:** cards for step 1 and step 2 overlap on the same side (`:1747`; y = 0.34 and 0.54 with h = 0.29).
- **Scroll direction can disagree with the action:** `scroll_dy` and `action` are separate fields (`:1730`). Derive the sign from the action.

### Thread safety and resources
- **Shared snapshot entries:** `SnapshotStore.get` returns the stored dict itself (`:701`), so callers could change it. Return a copy. Also, the TTL counts from creation while the LRU ordering updates on access; document that.
- **Unclamped capture settings:** `capture_local_macos_screen` doesn't clamp `quality` or `max_dim` (`:716`).
- **Wave 2 waits longer than needed:**
  - Screen swarm: wave 2 waits for all of wave 1 (`:1149`), but only the vision and OCR agents feed into it. Start the fusion step once those two finish.
  - Region swarm: same issue; only region-vision feeds wave 2.

### Leftovers and minor bugs
- `:1382-1383`: a leftover `for … : pass` loop that does nothing.
- `:1302`: the `full_b64` parameter is never used.
- `:1104`: `ocr_json[:2800]` cuts the JSON in the middle. Trim the list instead.
- `_trim` is duplicated (`rich_nexus.py:121`).
- `doe_nexus.py:195-196, 240-250`: a test-mock path lives in production `_post`, and an unused `self.connection` is created.
- `doe_nexus.py:153`: `SIZES[kind]` raises `KeyError` instead of `ValueError` when the kind is off-schema.
- `doe_nexus.py:287-293`: an excerpt with both cache and boolean cues loses the `CACHE_BRANCH` layout.
- `rich_nexus.py:149-150, 166-178`: label, body, mode and gauge text lengths aren't capped (the prompt asks for 24/140/18/90).
- `rich_nexus.py:161`: `plan.get('modes', [])` gives `None` for a JSON `null`, and `len(None)` raises `TypeError`.
- `rich_nexus.py:347`: `max_workers=0` raises when the topics list is empty.

---

**Suggested order:** P0-1 and P0-2 first (small changes, and they're what users will notice), then P0-3 together with P1-1 and P1-2 by putting the shared `_post` in one place, then the fusion and slot fixes along with the tests in items 12 and 13 that reproduce them.


---

## Part 2 — HTTP/SSE Server & Decision Model (26.9s, exit=0)


# Code Review: `server.py`, `decision.py`, `test_doe.py`

Scope reviewed in full: `server.py` (1172 lines), `decision.py` (1014 lines), `test_doe.py` (301 lines), plus cross-checks against `reader.html`, `extension/content.js`, `rich_nexus.py`, `render.py`, `doe_nexus.py`, `swarm_engine.py` to validate contracts and concurrency assumptions.

---

## P0 — Blockers

### P0-1. Wildcard CORS exposes screen capture and API-key-spending endpoints to any website
**`server.py:477-481`** (`_cors`), **`server.py:513-517`** (`do_OPTIONS`), consumed by every response (`server.py:487`, `647`, `935`).

```python
self.send_header("Access-Control-Allow-Origin", "*")
self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
```

The server binds `127.0.0.1` by default (`server.py:1146`), but the wildcard lets **any origin** make cross-origin requests:
- `POST /api/capture-local-screen` (`server.py:994-1014`) captures the user's macOS screen and returns `preview_data_url` in the response body. A malicious page can read it.
- `POST /api/swarm-screen` / `swarm-region` / `swarm-autopilot` (`server.py:1016-1135`) uploads screen images to Fireworks.
- `POST /api/analyze-page`, `/api/race`, `/api/stream-explain`, `/api/voice` burn the user's Fireworks API key credits.
- A cross-origin `POST` with `Content-Type: text/plain` is a CORS "simple request" — it reaches the handler with **no preflight at all** (the handler never checks `Content-Type`), and the preflight for `application/json` also succeeds because of the wildcard.

There is also no `Host` header validation, so DNS rebinding bypasses the loopback bind even after CORS is fixed.

**Fix:**
- Add `--allowed-origin` (repeatable) defaulting to same-origin plus `chrome-extension://<extension-id>` and `http://127.0.0.1:<port>` / `http://localhost:<port>`.
- In `_cors()`, read `self.headers.get("Origin")`; echo it only if in the allowlist, always send `Vary: Origin`, and **omit** `Access-Control-Allow-Origin` otherwise.
- In `do_POST`/`do_OPTIONS`, reject requests whose `Origin` is present but not allowlisted (`403`).
- Validate `Host` against the bound `host:port` (defeats DNS rebinding).
- Optionally require a per-session token header for stateful endpoints (`capture-local-screen`, `swarm-*`).
- Reject `POST` bodies whose `Content-Type` is not `application/json` (`415`), which also blocks simple-request abuse.

---

### P0-2. Unbounded request-body read allows trivial memory-exhaustion DoS
**`server.py:499-511`** (`_read_json`):

```python
length = int(self.headers.get("Content-Length", "0"))
...
raw = self.rfile.read(length)
```

`Content-Length` is attacker-controlled with no cap. Combined with P0-1, any web page can send `Content-Length: 2000000000` (with a `text/plain` body, no preflight) and force the server to allocate/read up to 2 GB per request across unbounded threads (`ThreadingHTTPServer`, `server.py:1138-1140`).

**Fix:**
```python
MAX_BODY_BYTES = 8 * 1024 * 1024  # 8 MB; screen snapshots are the largest legit payload
```
- Parse `Content-Length` strictly (reject non-numeric, negative, duplicate, or `Transfer-Encoding: chunked` with `400`/`411`).
- If `length > MAX_BODY_BYTES`: send `413`, set `self.close_connection = True`, and **do not** call `rfile.read(length)`.
- Read in a bounded loop, checking the running total, and cap image fields (`image_b64`, `crop_b64`) separately (~6 MB).

---

## P1 — High

### P1-1. No socket timeout and unbounded per-connection threads (slowloris / idle keep-alive exhaustion)
**`server.py:470-475`** (`Handler` has no `timeout`), **`server.py:1138-1140`** (`HoneycombServer`), **`server.py:471`** (`protocol_version = "HTTP/1.1"`).

`StreamRequestHandler` leaves the socket in blocking mode with no timeout, and `ThreadingHTTPServer` spawns one thread per connection with no cap. An HTTP/1.1 client can open N keep-alive connections and leave them idle (or send headers/body one byte at a time), pinning N threads forever. `request_queue_size` stays at the default 5, so modest bursts also get connection-refused.

**Fix:**
- On `Handler`: `timeout = 30` (BaseHTTPRequestHandler catches `socket.timeout` and sets `close_connection = True`), `disable_nagle_algorithm = True` (also improves SSE latency — see P1-4).
- On `HoneycombServer`: `request_queue_size = 64`.
- Add a global `threading.BoundedSemaphore` (e.g., 32) acquired before LLM/SSE work and released in `finally`, returning `503` when saturated. This also bounds P1-7's thread amplification.

### P1-2. Unread request bodies desynchronize HTTP/1.1 keep-alive connections
**`server.py:578-581`**:

```python
fn = routes.get(path)
if fn is None:
    self._json(404, {"error": "not found", "path": path})
    return
```

The 404 path returns **before reading the body**. On a persistent HTTP/1.1 connection the unread POST body is parsed as the next request line — request smuggling / connection corruption. The same happens when `Content-Length` fails to parse (`server.py:500-503` returns `{}` and leaves the body in the buffer) and when `rfile.read(length)` does a short read (`server.py:506`).

**Fix:**
- If a request has a body that will not be consumed (unknown route, bad `Content-Length`, `413`, malformed JSON), set `self.close_connection = True` before sending the error response.
- In `_read_json`, validate `Content-Length` strictly and loop until `length` bytes are read or EOF; treat short reads as `400` + `close_connection = True`.
- Reject `Transfer-Encoding` headers outright (`501`/`400` + close).

### P1-3. `resp.read(512)` blocks until 512 bytes accumulate — defeats incremental SSE flushing
**`server.py:709`**:

```python
raw_chunk = resp.read(512)
```

`http.client.HTTPResponse.read(amt)` (both the chunked `_read_chunked(amt)` path and `BufferedReader.read(amt)`) loops until it has `amt` bytes or EOF. With `max_tokens=560`, the entire response is only a few KB, so `frame`/`item` events are delayed until 512-byte boundaries instead of flushing as tokens arrive. The explicit `flush()` calls in `emit` (`server.py:661`) are therefore mostly cosmetic.

**Fix:** use `resp.read1(512)` (returns after a single underlying read) or `resp.readline()` per SSE line. Also note the manual SSE reader splits on `"\n"` only (`server.py:713`) — `readline()` handles `\r\n` and avoids the O(n²) `sse_buf` re-splitting.

### P1-4. Chunked SSE write errors are handled inconsistently between the two SSE implementations
**`server.py:657-661`** (`_h_stream_explain.emit`) vs **`server.py:944-960`** (`_begin_sse.emit`/`finish`).

- `_h_stream_explain.emit` has **no try/except**. A normal client disconnect raises `BrokenPipeError` from `self.wfile.write`, which is caught by the broad `except Exception` at `server.py:796`, prints a full traceback (`server.py:797`), attempts a doomed `emit("error", ...)`, and aborts the stream. Functionally the `finally` at `server.py:770-771` closes the upstream connection, but logs are polluted and a single transient write error kills the stream.
- `_begin_sse.emit` (`server.py:947-952`) swallows `OSError` silently and returns success, so the swarm engine keeps generating and calling `emit` on a dead socket until it finishes — burning Fireworks tokens and worker time for a disconnected client (and `finish()` still writes a terminator into the void).
- The two implementations also duplicate headers/framing (`server.py:646-653` vs `server.py:933-941`), so a framing fix must be made twice.

**Fix:** consolidate into one helper (e.g., `_begin_sse(lock_emit=True)`), have `emit` return a `bool` or maintain `self._client_alive`, and pass a cancellation predicate/`threading.Event` into the swarm stream functions so workers stop on disconnect. Downgrade disconnect to a debug log, not `traceback.print_exc()`.

### P1-5. Payload parsing uses bare `int()`/`float()` and assumes shapes — malformed input becomes 500s
**`server.py:601-602`** (`margin_px`, `max_slots`), **`server.py:974-975`** (`width`, `height`), **`server.py:1000-1001`** (`max_dim`, `quality`), **`server.py:1028`** (`max_cards`), **`server.py:1115`** (`step_index`), **`server.py:236, 300`** (`float(p.get("top"))`); **`decision.py:386-391`** (`p["in_viewport"]`, `text.strip()` assume `p` is a dict with `str` text).

Examples:
- `{"margin_px": "wide"}` → `ValueError` → generic 500 (`server.py:593`) instead of 400.
- `{"paragraphs": ["not", "dicts"]}` passes through `server.py:600` into `decision.analyze_article` → `score_paragraphs` → `p.get` / `text.strip()` → `AttributeError` → 500.
- `{"paragraphs": [{"text": 123}]}` → `AttributeError` in `_score_one`.
- `{"active_paragraph": [1,2]}` → `AttributeError` in `_fallback_voice_resolve` (`server.py:332`) and `decision.voice_resolve` (`decision.py:961` checks `dict`/`str` — that one is safe).
- `max_dim`/`quality` are unclamped: `max_dim=100000` or `quality=-50` flows into `capture_local_macos_screen` (`server.py:999-1002`).

**Fix:** add small validators and return `400` with a field-specific message:
```python
def _int_field(payload, key, default, lo, hi):
    try:
        v = int(payload.get(key, default))
    except (TypeError, ValueError):
        raise BadRequest(f"{key} must be an integer")
    return max(lo, min(hi, v))
```
Clamp: `margin_px` 0–4096, `max_dim` 320–3840, `quality` 10–95, `step_index` 0–1000, `width/height` 1–8192, and validate `paragraphs` is a list of dicts with string `text` (cap count, e.g., 500, and text length, e.g., 8000 chars) before dispatching.

### P1-6. No field-level size caps; string/array fields are unbounded
**`server.py:622`** (`term`), **`server.py:812`** (`transcript`), **`server.py:836`** (`term`), **`server.py:1025-1026, 1113-1116`** (`ocr_blocks`, `free_zones`, `history`).

Even with the P0-2 body cap, an 8 MB `transcript` or `history` array is forwarded into prompts and Fireworks requests. `_h_voice` sends `transcript` uncapped to `decision.voice_resolve`, which embeds it in `excerpt` (`decision.py:969`) with no truncation. `_h_race` embeds `term` uncapped in the prompt (`server.py:846`).

**Fix:** cap `term` ≤ 200 chars, `transcript` ≤ 2000, `ocr_blocks`/`free_zones` ≤ 200 entries with each string ≤ 2000 chars, `history` ≤ 20 entries; truncate and reject (`413`/`400`) over the limits.

### P1-7. Per-request connection pools and thread pools amplify load
**`decision.py:742-760`** (`RichNexus(api_key, pool_size=max(8, len(slots)))` + `prewarm` + `ThreadPoolExecutor(max_workers=len(slots))` per request), **`decision.py:971-975`** (new `RichNexus` per voice query), **`server.py:282`** and **`server.py:911`** (per-request `ThreadPoolExecutor`).

Every `/api/analyze-page` request opens `len(slots)` fresh TLS connections, warms them, uses each once, and closes them — while `server.py:66-72` already maintains a warm thread-safe `_NEXUS_CLIENT` singleton (`pool_size=16`). Under concurrent load: handler threads × request-local worker threads × TLS handshakes, all unbounded. `decision.py:757` also trusts caller-supplied `max_slots` with no clamp (`max_workers=len(slots)`).

**Fix:**
- Reuse the shared `RichNexus` singleton in `decision.analyze_article`/`voice_resolve` (pass it in or import a shared accessor), or at minimum use a bounded shared pool.
- Replace per-request `ThreadPoolExecutor` with a module-level bounded executor (e.g., 8 workers).
- Clamp `max_slots` inside `analyze_article` (`max(1, min(8, max_slots))`).
- Combined with the global semaphore in P1-1, this bounds total concurrency.

### P1-8. Unbounded work after client disconnect in swarm streams
**`server.py:1032-1047`, `1063-1078`, `1089-1102`, `1120-1135`** (and P1-4).

Because `_begin_sse.emit` swallows write failures (`server.py:951-952`), a disconnected client leaves the swarm stream running to completion. `/api/swarm-autopilot` in particular can make multiple Fireworks calls per step.

**Fix:** as in P1-4, have `emit` flip a per-request `self._disconnected` flag and pass a `should_stop()` callback / `threading.Event` into `stream_*_swarm`; also shorten upstream socket timeouts.

---

## P2 — Polish

### P2-1. Incremental UTF-8 decoding corrupts multi-byte characters split across 512-byte reads
**`server.py:712`**: `raw_chunk.decode("utf-8", "replace")` is stateless per chunk. A character split across the 512-byte boundary becomes two `U+FFFD` characters. LLM output frequently contains `→`, `°`, `λ`, `µ`, `×` (as seen in the project's own SVG content). The JSON stays parseable, but the `done` event and rendered SVG text are silently corrupted.
**Fix:** `decoder = codecs.getincrementaldecoder("utf-8")("replace")` and `sse_buf += decoder.decode(raw_chunk)`; flush with `decoder.decode(b"", final=True)` at EOF. Also cap `sse_buf` and `buf` (e.g., 256 KB) and abort if exceeded — currently a malformed upstream with no newlines grows `sse_buf` without bound (`server.py:712-713`).

### P2-2. Missing security headers
**`server.py:483-495`** (`_send`) and **`server.py:519-524`** (`_serve_html`) set only `Content-Type`/`Content-Length`/CORS. Add on all responses: `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cross-Origin-Resource-Policy: same-origin`; on HTML: a `Content-Security-Policy` (the pages use inline scripts, so at minimum `default-src 'self'; frame-ancestors 'none'` plus `'unsafe-inline'` for script/style if required) and `X-Frame-Options: DENY`. Also consider suppressing `Server: HoneycombMarginalia/1.0` (`server.py:472`) or keeping it minimal.

### P2-3. Exception details leaked to clients
**`server.py:593`** (`f"{type(exc).__name__}: {exc}"`), **`server.py:799`**, **`server.py:1045, 1076, 1100, 1133`**, plus upstream body echoed in `server.py:170, 191` (`raw[:300]`) and `decision.py:474`. File paths, upstream error bodies, and internal types leak to the caller.
**Fix:** return a generic message with a request/error id, log the full traceback server-side once; keep detailed messages behind a `--debug` flag.

### P2-4. New SSL context and uncapped error read on every Fireworks call
**`server.py:49-53`** creates a new `SSLContext` and reloads CA certs on every `_fireworks_post`/`_fireworks_stream` call (`server.py:160, 175`); `decision.py:430-440` already caches one (`_SSL_CTX`, though its lazy init isn't locked — benign duplicate creation, wrap in a lock for cleanliness). **`server.py:189`** does `resp.read()` on non-200 upstream responses without a cap; use `resp.read(4096)`.

### P2-5. Fallback path drifts from `decision.py` contract
- Voice commands: `_fallback_voice_resolve` returns `"next"`, `"prev"`, `"cooling"`, `"heating"`, `"run_motor"`, `"stop_motor"`, `"play"`, `"pause"` (`server.py:342-376`); `decision.voice_resolve` returns `"step_delta"` ±1, `"mode"`/`"cooling"`, `"state"`/`"deep_torpor"`, etc. (`decision.py:907-942`). `reader.html:1581-1589` normalizes both, so the reader survives, but any other client (e.g., a future extension caller) sees two different APIs.
- Phase parsing: fallback regex `\bphase\s*(\d{1,3})\b` (`server.py:370`) does **not** match `"set phase to 180"` or `"phase shift 90"`, while `decision.py:829` does — so the exact input tested in `test_doe.py:284` behaves differently depending on whether `decision.py` is present (fallback would call Fireworks and spawn a diagram).
- Stop: fallback treats bare `"stop"` as `pause` (`server.py:368`); `decision.py:828` only matches `pause`, so bare `"stop"` triggers an LLM call.
- `/api/analyze-page` slot schema: fallback slots have `{paragraph_id, top, placement, score}` (`server.py:301-309`); `decision.py` slots have `{paragraph_id, term, anchor_phrase, reason, excerpt, placement, anchor_top, score, signals}` (`decision.py:711-726`). Diagrams use `top` (fallback, `server.py:263`) vs `anchor_top` (decision, `decision.py:775`). `reader.html` doesn't currently read `anchor_top` (it re-derives position from `paragraph_id`), but the schemas should be aligned — e.g., have fallback emit `anchor_top` and the decision-shaped slot fields, and reuse the decision regexes in the fallback.

### P2-6. Silent import failures and no negative caching
**`server.py:81-87`** and **`server.py:96-102`** swallow `importlib.import_module` exceptions without logging, and don't cache the failure — every request re-attempts the import (and silently degrades to fallback, masking a broken deployment). Log the traceback once and cache a sentinel failure.

### P2-7. Shutdown and resource cleanup
**`server.py:1160-1167`**: `serve_forever()` is only interrupted by `KeyboardInterrupt`; no `SIGTERM` handler, no `httpd.shutdown()`, and `_NEXUS_CLIENT.close()` runs without `_NEXUS_LOCK` while daemon handler threads may still be mid-request (`_get_nexus`/`RichNexus._post` pool access). The swarm prewarm thread (`server.py:1154`) is never joined or torn down.
**Fix:** register `signal.signal(SIGTERM, ...)` calling `httpd.shutdown()` from a thread (or use a `shutdown_event`), acquire `_NEXUS_LOCK` when closing, and close the swarm pool if it exposes one.

### P2-8. SSE headers sent before upstream is established; upstream errors surface as HTTP 200
**`server.py:646-653`** sends `200` + chunked headers before `_fireworks_stream` (`server.py:705`). A missing/invalid API key (401) or Fireworks outage is reported as an SSE `error` event under HTTP 200. Acceptable for the reader (which handles `evName === 'error'`, `reader.html:1535`), but worth documenting; alternatively connect upstream first and return a real 502 JSON if the connection/first byte fails.

### P2-9. Race/analyze failure modes discard partial results
**`server.py:911-915`**: `_h_race` awaits `fut_raw.result()` then `fut_hc.result()`; if either raises, the whole endpoint 500s even if the other succeeded, and the second future still runs to completion before the `with` exits. `decision.py:757-758`: `ex.map` in `analyze_article` propagates a single diagram failure as a 500 for the whole page (whereas `_fallback_analyze_page` records failures in `skipped`, `server.py:294-298`). Catch per-future/per-slot exceptions and report partial results + `skipped` entries.

### P2-10. Minor: JSON body that is not an object silently becomes `{}`
**`server.py:508-509`**: `return data if isinstance(data, dict) else {}`. A JSON array/string body is treated as an empty object rather than `400`. Return `400` for non-dict JSON to make client bugs visible.

### P2-11. Minor: `_extract_completed_items` rescans the whole buffer per token
**`server.py:754`** calls `_extract_completed_items(buf)` on every streamed piece, each time scanning from the start of `"items"` — O(n²) in output length. Bounded by `max_tokens=560` today, but a persistent scan cursor (resume from the last scanned index) is a trivial improvement. Also `_extract_complete_json_string` is re-run three times per piece for `kind`/`theme`/`subtitle` (`server.py:738-740, 756-758`).

---

## Backwards compatibility & test coverage

### Verified compatible
- `reader.html` consumes exactly the events emitted by `/api/stream-explain` (`frame`, `item`, `done`, `error`) and the fields the server sends (`reader.html:1501-1535` vs `server.py:743-795`).
- `reader.html:1581-1589` normalizes both the `decision.py` command vocabulary and the flat fallback vocabulary, so the P2-5 drift does not break the current reader.
- `server.py:605-610` and `820-825` call `decision.analyze_article` / `decision.voice_resolve` with signatures matching `decision.py:583-588` / `890-895`.
- `/api/health` (`server.py:536-560`) exposes `has_decision` and `swarm_ready`, allowing clients to detect fallback mode.
- `test_doe.py:258-288` (`score_paragraphs`, `voice_resolve`) remains green against the current `decision.py`; `test_context` (`test_doe.py:31-35`) is safe because `doe_nexus.py:202` wraps `_lookup` per instance, not on the class.

### Test gaps in `test_doe.py`
`test_doe.py` has **zero coverage of `server.py`** — no tests for `_read_json`, body caps, routing/404, SSE framing, CORS, fallback-vs-decision parity, or any handler. `test_svg_lint_all_live_outputs` (`test_doe.py:224-239`) silently no-ops when the optional `new-results.json` / `rich-results.json` fixtures are absent, so it provides no protection in a clean checkout.

**Suggested additions** (new `test_server.py`, using an ephemeral port and mocked Fireworks):
1. `_read_json`: oversized `Content-Length` → `413` + connection closed; malformed `Content-Length` → `400`; non-dict JSON → `400`; short body → `400`.
2. Unknown `POST` route with a body → `404` and `close_connection` set (no desync on a pipelined follow-up request).
3. `_h_stream_explain` with a fake `_fireworks_stream` yielding split multi-byte UTF-8 and multi-chunk SSE → assert valid chunk framing, incremental `frame`/`item` events, and a correct `done` payload (this catches P1-3 and P2-1).
4. Client disconnect mid-SSE → no unhandled exception, upstream connection closed (assert fake conn `.close()` called).
5. CORS: disallowed `Origin` → no `Access-Control-Allow-Origin`; allowed origin echoed with `Vary: Origin`.
6. Handler input validation: non-integer `margin_px`/`max_cards`/`step_index`, non-list `paragraphs`, non-dict `active_paragraph` → `400` (not `500`).
7. Parity test: same voice transcripts through `_fallback_voice_resolve` and `decision.voice_resolve` for the command set in `test_local_voice_commands` (currently `"set phase to 180"` fails the fallback parser — P2-5).

---

### Priority summary
| Priority | Count | Headline |
|---|---|---|
| P0 | 2 | Wildcard CORS exposing screen capture/API spend; unbounded body read |
| P1 | 8 | Timeouts/thread caps; keep-alive desync; `read(512)` buffering; SSE error/cancel handling; input validation; field caps; per-request pools; post-disconnect work |
| P2 | 11 | UTF-8 chunk decode; security headers; error leakage; SSL context reuse; fallback schema drift; silent import retries; shutdown; SSE status semantics; partial results; non-dict JSON; O(n²) rescan |

The two P0s are both remotely triggerable from any browser tab against the default `127.0.0.1:8765` bind and should be fixed before any other work.


---

## Part 3 — Native macOS Swift 6 Overlay & Computer-Use Actuator (234.6s, exit=0)


I read both files in full and checked them against the parts of `overlay.html`, `server.py` and `swarm_engine.py` they talk to.

**Not verified:** I couldn't run `swiftc -typecheck -swift-version 6` because the command needed approval in this session. The existing binary only shows the file compiles in the default Swift 5 language mode. The Swift 6 notes below come from reading the code, not from compiler output.

---

## P0 — Blockers

### P0-1. Any page loaded in the overlay can trigger real clicks and screen captures, with no checks
`macos/HoneycombOverlay.swift:529-585`, `:725-761`, `:466-481`
- `userContentController(_:didReceive:)` handles `performAction`, `captureScreen` and `captureRegion` from any frame and any origin. It never checks `message.frameInfo.isMainFrame` or `message.frameInfo.securityOrigin`.
- There is no `webView(_:decidePolicyFor:decisionHandler:)`. If the overlay ever navigates away (a link inside a card, a redirect, an iframe), the new page still has `window.webkit.messageHandlers.honeycomb`.
- The clicks are driven by model output, and the model is reading untrusted screen text. Text on a web page can push the autopilot toward `click_target`. Nothing asks the user before a real click (`:746-754`).
- The Swift side also doesn't validate its inputs. Missing `x`/`y` default to `0.5` (`:577-578`), which clicks the centre of the screen. `NaN` is not rejected, and values outside 0..1 aren't clamped, so a click can land on a different monitor. The server does clamp (`swarm_engine.py:1728-1729`), but anything that can reach the bridge skips the server.

**Fix:**
```swift
guard message.frameInfo.isMainFrame,
      message.frameInfo.securityOrigin.host == "127.0.0.1",
      message.frameInfo.securityOrigin.port == port else { return }
```
- Add a navigation policy that allows only `http://127.0.0.1:<port>/overlay`.
- In `performComputerUseAction`, reject non-finite values and require `0...1`.
- Gate `click_target` behind a native confirmation (a short HUD with a countdown that Esc cancels), or allow scroll only by default.

### P0-2. `HONEYCOMB_PORT` breaks the overlay
`launch_overlay.sh:7,31` vs `macos/HoneycombOverlay.swift:331`

The script starts the server on `$HONEYCOMB_PORT`, but Swift hardcodes `8765`. Any other port gives a blank, transparent window. This is worse if something unrelated is listening on 8765, because the overlay then loads that page, with the bridge powers described in P0-1.

**Fix:** read the port in Swift:
```swift
private let serverBase = "http://127.0.0.1:\(ProcessInfo.processInfo.environment["HONEYCOMB_PORT"] ?? "8765")"
```
Also `export HONEYCOMB_PORT="$PORT"` in the script.

---

## P1 — High

### Swift 6 / concurrency

**P1-1. Swift 6 strict concurrency isn't turned on** (`launch_overlay.sh:19`). `swiftc` defaults to Swift 5 language mode, so none of the Sendable or isolation checks you're relying on actually run.

**Fix:** add `-swift-version 6 -target arm64-apple-macos14.0`. macOS 14 is required for `SCScreenshotManager`, and the explicit target stops builds changing with the host OS.

**P1-2. Vision OCR, JPEG encoding, base64 and JSON all run on the main thread.**
- `captureAndUploadFullScreen` (`:597-613`), `captureAndSendRegion` (`:635-645`) and `pollWatchDiff` (`:706-707`) are `@MainActor`. Only the SCK call (`:596`) leaves the main thread. Everything after it runs synchronously on main.
- Accurate OCR on a region, or fast OCR on a 5K display, takes hundreds of milliseconds. Watch mode repeats this every 2.5 s, which stalls the 33 Hz hit-testing and the ink drawing.
- The `CaptureResult` struct (`:36-43`) is defined but never used, which suggests this was meant to run off the main thread.

**Fix:** make one off-main pipeline that returns a `Sendable` result:
```swift
@concurrent nonisolated static func analyze(displayID:excluding:) async throws -> CaptureResult  // Swift 6.2
// or: try await Task.detached(priority: .userInitiated) { … }.value
```
Do capture, OCR, free-zone detection, encoding and fingerprinting inside it, and hop back to main only for `sendToJS`. Use `CGImageSource` rather than `NSImage` (`:252-253`) so the ink decode is safe off main.

**P1-3. The `AppDelegate` can be freed before launch** (`:780-782`). `NSApplication.delegate` is a weak reference, and the local `delegate` isn't used after it's assigned. With `-O`, Swift is allowed to release an object after its last use. Today the WebKit handler reference (`:467`) only keeps it alive after `applicationDidFinishLaunching`, which is too late.

**Fix:** `withExtendedLifetime(delegate) { app.run() }`, or keep it in a `static let`.

**P1-4. Captures can overlap and arrive out of order** (`:552`, `:562`, `:718`).
- Pressing the hotkey repeatedly, plus watch mode, starts several `Task`s at once. They race, and `snapshot_ready` can arrive in the wrong order.
- `pollWatchDiff` takes a second, full capture plus OCR (`:718`) right after the one it just did.

**Fix:**
- Keep one `currentCapture: Task<Void, Never>?`, cancel it before starting a new one, and add a request ID to each reply.
- Pass the existing image/OCR result into the upload step instead of capturing again.

### Multiple monitors and coordinates

**P1-5. If the display isn't found, the wrong display is captured silently** (`:65`). `?? content.displays.first` means OCR coordinates, crops and autopilot clicks all refer to a different display than the overlay. **Fix:** throw instead of falling back.

**P1-6. Autopilot clicks use whichever display is active now, not the one the screenshot came from** (`:726-734`).
- `nx`/`ny` are relative to the screenshot's display.
- `performComputerUseAction` uses the current `activeScreen`, which `alignToMouseScreen` (`:551`) can change between the capture and the action.

**Fix:** store the `CGDirectDisplayID` with each snapshot, send it back with the action, and use `CGDisplayBounds(thatID)`. The mapping itself is correct: `CGDisplayBounds` uses top-left global coordinates, the same as `CGEvent`.

**P1-7. The overlay moves between screens and leaves ink and pins misplaced** (`:439-445`). A scan on the other monitor moves the window. Existing pins, ink and cards (stored in CSS pixels) are then drawn on the wrong display, and the resize handler (`overlay.html:588-596`) redraws old strokes at the old positions. There's also no observer for `NSApplication.didChangeScreenParametersNotification`, so after unplugging a display or changing resolution the window keeps its old frame.

**Fix:**
- Send `{"type":"screen_changed", "displayID":…}` so JS can clear or reproject.
- Observe screen-parameter changes and re-run `alignToMouseScreen`.
- Compare `displayID`s, not `NSScreen` instances.

**Checked and correct:**
- Vision flip (`:97`): `1 - y - h` correctly converts bottom-left to top-left.
- Free-zone detection (`:131`, `:162`): row 0 of the bitmap context is the top of the image, so it lines up with the top-left OCR coordinates.
- Hit-test flip (`:514-515`): uses Cocoa global coordinates and the window frame, then converts to WebKit top-left points, which equal CSS pixels at page zoom 1.

### ScreenCaptureKit self-exclusion

**P1-8. Self-exclusion fails open and doesn't cover all of the app's windows** (`:68-69`).
- If the overlay's `SCWindow` isn't in the list (timing, a Space change), `excluded` is empty and the overlay's own cards get OCR'd. In watch mode that feeds back: the overlay changes, the fingerprint changes, and it rescans.
- Matching one window also misses WebKit's own windows (`<select>` popups, context menus, tooltips) and the menu bar item.

**Fix:** exclude the whole app:
```swift
let me = content.applications.filter { $0.processID == ProcessInfo.processInfo.processIdentifier }
let filter = SCContentFilter(display: scDisplay, excludingApplications: me, exceptingWindows: [])
```
If `me` is empty, throw. Cache the `SCShareableContent` and refresh it when screens change, rather than querying every 2.5 s.

**On `sharingType` (`:463`):** `.readOnly` is already the default, so this line does nothing, but it does match your intent: QuickTime, Loom and OBS record the overlay. Our own captures don't depend on it, because they use the `SCContentFilter`. Don't switch to `.none` to hide the overlay from screen sharing. From memory (I didn't check this), recent macOS versions no longer reliably honour it for ScreenCaptureKit recorders, so filter-based exclusion is the reliable mechanism.

### Hit-testing and safety of synthetic events

**P1-9. The scroll amount calculation is broken** (`:739`). `max(4, scrollDy)` with the server's `-6` gives `4`, so scroll-down is always `-4` lines whatever the model asks. Scroll-up has no upper limit on the Swift side.

**Fix:**
```swift
let mag = Int32(min(15, max(1, abs(scrollDy))))
let dy = action == "scroll_down" ? -mag : mag
```

**P1-10. Synthetic clicks can hit Honeycomb's own pins** (`:735-760`). `ignoresMouseEvents = true` is set, but the 30 ms timer (`:491`) can turn it back off before the window server delivers the posted events. Pins are drawn at the target term, so the click often lands on Honeycomb's own pin. `prevIgnore` is saved and then thrown away (`:757`).

**Fix:** add `private var suppressHitTest = false`. Set it before posting, skip `updateMousePassThrough` while it's set, and clear it after about 150 ms with `Task { @MainActor in try? await Task.sleep(for: .milliseconds(150)); … }`.

**P1-11. If the WebContent process crashes, the overlay can block the whole screen** (`:500-507`). In lasso or paint mode, `captureAllMouse = true` makes an invisible full-screen window that takes every click. If the WebContent process crashes or the page fails to load, nothing resets it. Only the menu bar's Quit item still works.

**Fix:**
- Implement `webViewWebContentProcessDidTerminate` and `didFail`/`didFailProvisionalNavigation`: reset `captureAllMouse = false`, set `ignoresMouseEvents = true`, and reload with backoff.
- Add a native Esc escape hatch.

### Hotkeys and launch

**P1-12. The global hotkeys override common app shortcuts** (`:404-411`). `RegisterEventHotKey` takes ⌘⇧P (VS Code command palette), ⌘⇧X (VS Code extensions), ⌘⇧H (Finder Home), ⌘⇧L and ⌘⇧A away from every app. Failures are dropped silently (`:415`).

**Fix:** use ⌃⌥⌘ or ⌥⇧ combinations, report failed registrations to JS and the menu, and make the bindings configurable.

**P1-13. The launch script trusts whatever answers on the port** (`launch_overlay.sh:29-39`).
- Any process answering `/api/health` is accepted.
- If our server fails to start (port taken, Python error), the 6 s loop times out and the overlay launches anyway.

**Fix:** after the loop, check `kill -0 "$SERVER_PID"` and health, and `exit 1` on failure. Ideally have `/api/health` return a per-launch token that the script generates and passes to both processes.

**P1-14. Permissions are granted to the terminal, not to Honeycomb.** A bare `swiftc` binary launched from a terminal gets its Screen Recording and Accessibility permissions through the terminal app. That gives every program run from that terminal click and screen access. If it's launched some other way, each rebuild changes the code signature and resets the grants.

**Fix:** build a minimal `.app` with an `Info.plist`, a stable bundle ID and a consistent `codesign` identity.

---

## P2 — Polish

| # | Location | Issue | Fix |
|---|---|---|---|
| 1 | `:71-72` | `SCDisplay.width/height` are in points, so Retina captures are 1×. Circle-to-Explain OCR (`:643`) runs on half-resolution pixels. | Region/accurate captures: multiply by `screen.backingScaleFactor`. Keep 1× for watch mode. |
| 2 | `:241-244` vs `:260-263` | Screen crop uses 16 px minimums, ink crop uses 8 px, and `.integral` rounds each at a different pixel scale, so ink can drift by a pixel or two at the edges. | Compute one normalised rect, clamp it to 0..1 once, then scale it into each image. |
| 3 | `:119, :208, :268` | `CGColorSpaceCreateDeviceRGB()` loses the P3 capture's colours, so the colour of ink annotations shifts. | Use `CGColorSpace(name: CGColorSpace.sRGB)`. |
| 4 | `overlay.html:1538` | Sends the full-screen 2× PNG (5K = 5120×2880) as base64 over the bridge. | Crop the ink canvas in JS to `cropRect × dpr` before `toDataURL`. |
| 5 | `:491-495` | The 33 Hz timer creates a `Task` every tick, polls even when idle, and stops while menus are open (default run-loop mode). | Run in `.common` mode with `MainActor.assumeIsolated { … }`, or use `NSEvent.addGlobalMonitorForEvents(matching: .mouseMoved)` plus a local monitor (mouse monitors don't need Accessibility). |
| 6 | `:504` | `activate(ignoringOtherApps:)` is deprecated on macOS 14. Taking focus also changes the frontmost app during a capture. | Use an `NSPanel` with `.nonactivatingPanel`, and `NSApp.activate()` only when text input is needed. |
| 7 | `:522` | `makeKey()` on hover does nothing useful while the app is inactive, and can grab key focus unexpectedly. | Remove it, and make the window key when it's clicked. |
| 8 | `:436` | `NSMouseInRect(…, false)` excludes the screen's top edge (`y == maxY`), so it falls back to `NSScreen.main`. | Use `NSPointInRect` with a ±1 pt inset, or check `frame.insetBy(dx:-1, dy:-1)`. |
| 9 | `:300-325` | Uses a global `nonisolated(unsafe) weak var`. The handler doesn't check `hkID.signature` and always returns `noErr`. `InstallEventHandler`'s status and ref are discarded. Nothing calls `UnregisterEventHotKey`. | Pass `Unmanaged.passUnretained(self).toOpaque()` as `userData`. Check the signature (`0x48434D42`) and return `eventNotHandledErr` otherwise. Store the `EventHandlerRef`. Unregister in `applicationWillTerminate`. Use `MainActor.assumeIsolated` (Carbon runs on main) instead of a `Task` hop. |
| 10 | `:740-754` | Down/up are posted with no click state and no gap between them, and the cursor isn't restored. Some apps ignore the click. | Use `CGEventSource(stateID: .hidSystemState)` and `setIntegerValueField(.mouseEventClickState, value: 1)`, wait about 30 ms between down and up, then restore the cursor position. |
| 11 | `:726` | `AXIsProcessTrusted` is the wrong check for posting events. | Use `CGPreflightPostEventAccess()` / `CGRequestPostEventAccess()`. |
| 12 | `:716-718` | Watch mode can start a full LLM swarm run every 2.5 s during video or scrolling. | Add a cooldown (≥15 s) and only trigger after the screen has been stable for two ticks in a row. |
| 13 | `:675` | No HTTP status check and no timeout on the upload. | Check `(resp as? HTTPURLResponse)?.statusCode == 200` and set `req.timeoutInterval = 10`. |
| 14 | `:471` | Uses private KVC `drawsBackground`. | Acceptable outside the App Store. Otherwise add `underPageBackgroundColor = .clear` and use it on macOS 12+. |
| 15 | `:460` | At `.floating` level the menu bar and notch cover the top ~24–37 pt of the overlay, while OCR coordinates include that strip. | Keep `NSScreen.safeAreaInsets` / `visibleFrame` out of the JS layout so the dock and pins avoid it. |
| 16 | `:6, :36, :47` | Unused `UniformTypeIdentifiers` import and unused `CaptureResult` (until P1-2). `@MainActor` on an `NSWindow` subclass is redundant. | Remove them. |
| 17 | `:758` | `DispatchQueue.main.asyncAfter` in Swift 6 code. | Use `Task { @MainActor in try? await Task.sleep(…) }`. |

The biggest fixes are the bridge origin check and click validation (P0-1), the port mismatch (P0-2), and moving OCR off the main thread (P1-2).


---

## Part 4 — Transparent Desktop Overlay UI (overlay.html) (37.3s, exit=0)


# Deep review — `overlay.html` (1,592 lines)

I read the file end-to-end and cross-checked the SVG/event contracts against `swarm_engine.py`, `server.py`, `iso_bench.py`, `studio.py`, and `macos/HoneycombOverlay.swift` so the findings below reflect the real payloads, not assumptions.

Verified-safe baseline: annotation/region-pin geometry is numerically coerced (`a.x * W`, etc. at `overlay.html:762-765`, `792-794`), so those cannot break out of SVG attributes; `COLOR_MAP` lookups are allowlisted; agent chips, HUD counters, cursor narration, and insight pin text all use `textContent` or `esc()`.

---

## P0 — Blocker

### P0-1. Raw LLM/server SVG injected via `innerHTML` → XSS with native-bridge reach
**`overlay.html:985`** — `stage.innerHTML = cardData.svg_inline || '';`

`svg_inline` is generated from LLM output (`swarm_engine.py:1237`, `1466`, `1601`) and injected verbatim. `innerHTML` does not execute `<script>`, but it **does** execute:
- event handlers: `<svg onload=…>`, `<rect onmouseover=…>`, `<animate onbegin=…>`, `<set attributeName=href to="javascript:…">`
- `<foreignObject><img src=x onerror=…></foreignObject>`
- `<a href="javascript:…">`, `<use href="https://…">`, `<image href="…">` (exfiltration beacon)

Because the page has a live native bridge (`window.webkit.messageHandlers.honeycomb`, `overlay.html:532`, `601-607`), injected script can call `postNative({type:'captureScreen'})`, `captureRegion`, or `performAction` (native clicks/scrolls) and `fetch` the local API. This is the only true blocker in the file.

**Fix:** Sanitize before insertion. Either vendor DOMPurify with `USE_PROFILES: { svg: true, svgFilters: true }`, or parse with `new DOMParser().parseFromString(svg, 'image/svg+xml')` and walk the tree, removing: `script`, `foreignObject`, `iframe`, `object`, `embed`, `animate*`, `set`, `handler`, every `on*` attribute, `href`/`xlink:href` values not starting with `#`, and `style` values containing `url(` or `expression(`. Then `stage.replaceChildren(importNode(...))`. Also reject these in the server's `_compile_and_lint` so the contract is enforced twice.

### P0-2. Unescaped `svg_us` in the card header template
**`overlay.html:970`** — ``<span class="hc-us">${cardData.svg_us ? `${cardData.svg_us} µs` : ''}</span>``

Same class of bug: server-supplied value interpolated into `innerHTML` without `esc()` or `Number()`. If `svg_us` is ever a string (`"<img src=x onerror=…>"`), it executes. The other header fields (`term`, `kind`, `theme` at 968-975) are escaped; this one was missed.

**Fix:** `${Number.isFinite(Number(cardData.svg_us)) ? `${Number(cardData.svg_us).toFixed(1)} µs` : ''}`.

---

## P1 — High

### P1-1. STATES gauge needle hook never matches the generated SVGs
**`overlay.html:1010-1019`** — `stage.querySelector('[data-gauge-needle="${gi}"]')`

The generators do not emit `data-gauge-needle`. They emit `.hc-needle` with a per-step angle CSV:
- `iso_bench.py:599` → `<g class="hc-needle" data-angles="-100.0,-50.0,…" style="transform-origin:0 0;transform:rotate(init)">`
- The existing working implementation in `studio.py:1871-1876` queries `.hc-needle[data-angles]` and rotates to `angles[idx]`.

Result: `needle` is always `null`; clicking any step pill never moves the dial.

**Fix:** Replace the block with:
```js
stage.querySelectorAll('.hc-needle[data-angles]').forEach((nEl, gi) => {
  const angles = (nEl.getAttribute('data-angles') || '').split(',').map(Number).filter(Number.isFinite);
  const g = cardData.gauges && cardData.gauges[gi];
  let deg;
  if (angles.length && idx >= 0) deg = angles[Math.min(idx, angles.length - 1)];
  else if (g && g.values && idx >= 0) deg = -110 + (Math.max(0, Math.min(100, Number(g.values[idx]) || 0)) / 100) * 220;
  if (deg != null) nEl.style.transform = `rotate(${deg}deg)`;
});
```
Also reset to `angles[0]` when `idx < 0` (currently `setStep(-1)` leaves the needle stuck on the last step, `overlay.html:1010` guard).

### P1-2. Wave phase slider is a dead control — only updates its own label
**`overlay.html:1060-1070`** — the `input` handler does `sp.textContent = `${inp.value}°`` and nothing else. No SVG element or CSS custom property is touched, and no generator produces a phase-bearing wave rig (`grep phase` in `iso_bench.py`/`render.py` is empty).

**Fix:** Wire it to a real hook, e.g. set `stage.style.setProperty('--wave-phase', inp.value + 'deg')` and add a `.hc-svg-stage[data-theme="wave"] [data-role="wave"] { transform: translateX(calc(var(--wave-phase) / 180 * 12px)); }` (or translate the wave path). If no rig supports phase, remove the control rather than shipping a no-op.

### P1-3. Mode toggle `data-sim` heuristic is wrong and never initialized
**`overlay.html:1040-1059`** (specifically `1050-1051`):
```js
const simOn = /motor|spin|run|flow|on|live|active/i.test(m.name);
stage.dataset.sim = simOn ? 'on' : (mi === 1 ? 'on' : 'off');
```
Three problems:
1. Any mode at index 1 forces `data-sim="on"` — clicking "Cooling" or "Cutaway" turns on the spin/flow animations.
2. The regex misses the actual generated names ("Heating"/"Cooling", `iso_bench.py:460-461`), and `studio.py:166` already has a richer check using `name + summary`.
3. On card creation `stage` is hard-coded `data-sim="off"` (`overlay.html:975`); if mode 0 is the spinning mode, the animation doesn't run until the user clicks a mode button.

Also `overlay.html:191-192` always animates `.hc-flow-line` on `thermal` theme regardless of `data-sim`/`data-mode` — confirm that's intended, otherwise it contradicts the mode toggle.

**Fix:** Mirror `studio.py:166`:
```js
const triggersSim = (m) => /(spin|motor|run|flow|live|active|heat|hot|current|charging)/i.test(`${m.name||''} ${m.summary||''}`);
const simFlags = modes.map(triggersSim);
stage.dataset.sim = simFlags[0] ? 'on' : 'off';   // on creation
// on click:
stage.dataset.sim = simFlags[mi] ? 'on' : 'off';
```
Also call `scheduleHitReport()` after `detail.innerHTML` at `1055` (card height changes).

### P1-4. Leaving mode mid-gesture orphans `currentStroke` / `lassoPoints` permanently
**`overlay.html:638-654`, `878-941`, `1241`**

- Pressing **Esc** (`657-659`) during a paint stroke or lasso calls `setMode('idle')`, but `state.currentStroke` / `state.lassoPoints` are not cleared. `pointerup` (`905-941`) checks `state.mode === 'paint'`/`'lasso'` → false → the stroke is never pushed to `state.strokes` and never cleared. `redrawPaintCanvas` (`836-838`) keeps drawing `state.currentStroke` forever, and **"Clear Ink" / Undo cannot remove it** (`1504-1511` only touch `state.strokes`).
- Same for lasso: `lassoPoints` stays populated and the dashed lasso stays painted on every redraw.
- `clearAll()` resets `lassoPoints` (`1241`) but **not** `currentStroke`.
- `paintCanvas` also has no `pointercancel` handler; a canceled pointer leaves the same orphaned state.

**Fix:**
- In `setMode()`, when leaving `paint`/`lasso`, finalize or discard: `state.currentStroke = null; state.lassoPoints = []; redrawPaintCanvas();`
- In `pointerup`/`pointercancel`, branch on state (`if (state.currentStroke)` / `if (state.lassoPoints.length)`) rather than on `state.mode`.
- Add `pointercancel` and `lostpointercapture` listeners that clear `currentStroke`/`lassoPoints` and redraw.
- Add `state.currentStroke = null;` in `clearAll()`.

### P1-5. Walkthrough interval leaks when a card with the same `card_id` is replaced
**`overlay.html:945-949`**
```js
if (existing) {
  existing.el.remove();
  state.cards.delete(cardData.card_id);
}
```
`existing.walkthroughTimer` is never cleared (compare `btn-close` at `1117` and `clearAll` at `1233`, which do clear it). A re-scan that reuses a `card_id` while "▶ Walk" is running leaks an interval that calls `setStep` on a detached DOM every 1.7 s forever, growing one timer per rescan.

**Fix:** `if (existing.walkthroughTimer) clearInterval(existing.walkthroughTimer);` before `existing.el.remove()`.

### P1-6. Dragging a card past its original bounds loses the native mouse capture
**`overlay.html:1127-1147`** + **`macos/HoneycombOverlay.swift:497-522`**

The native side polls every 30 ms and flips `ignoresMouseEvents = true` the moment the cursor leaves the last-reported `hitRegions` (`Swift:516-522`). `pointermove` updates `el.style.left/top` and calls `renderInkSvg()` but **never calls `scheduleHitReport()`** — the hit rect stays at the card's pre-drag position. Drag the card further than its own width/height and events start passing through the window; the drag stalls. Same staleness applies during `pointermove` to the leader arrow's native redraw.

Also missing: `pointercancel` / `lostpointercapture` on `head`, and no `e.buttons` check in `pointermove` — after a canceled capture, hovering the header can drag the card with no button pressed.

**Fix:** call `scheduleHitReport()` inside the drag `pointermove` (it's rAF-coalesced), or send `postNative({type:'dragActive', active:true/false})` and have Swift skip pass-through while dragging. Add `pointercancel`/`lostpointercapture` to clear `dragStart` and remove `is-dragging`, and guard `if (!dragStart || e.buttons === 0) return;`.

### P1-7. `renderInkSvg()` rebuilds the entire SVG on every drag mousemove
**`overlay.html:1140` → `750-827`**

Each pointermove replaces `inkSvg.innerHTML` wholesale (`827`), which:
- restarts `.hc-ink-draw`, `.hc-ink-fade`, and `.hc-pulse-ring` CSS animations on **all** annotations and region pins every frame (visible flicker/replay),
- calls `getBoundingClientRect()` for every card (`807`), forcing layout each move,
- re-creates `<defs>` and every leader `<g>`.

**Fix:** Give leader arrows their own `<g id="leaders">` and only rebuild that group during drag (or set `d`/`cx`/`cy` on persistent nodes); rAF-throttle the update. Only full-render when annotations/pins/cards change.

### P1-8. Autopilot loop edge cases
**`overlay.html:1262-1345`, `1560-1562`**

1. **No re-entrancy guard** (`1262-1265`). `runAutopilotStep` doesn't check `state.busy` or a run token. A duplicate `snapshot_ready` from native (`1560-1562` calls it unconditionally) starts two concurrent SSE loops that both mutate `state.autopilotStep` / `autopilotHistory`.
2. **Untracked `setTimeout`** (`1316-1318`). Stop + restart autopilot within 1.5 s leaves the old timer alive; the callback only checks `state.autopilotActive` (now `true` for the *new* run) and fires a second `requestAutopilotCapture()` → duplicate capture/step.
3. **No `AbortController`.** `toggleAutopilot` stop (`1333-1337`) and `clearAll` (`1247`) set the flag but do not abort the in-flight `consumeSSE` fetch. Late `diagram_card` / `ink_layer` / `cu_action` events still mutate the DOM after Stop or Clear, and `state.busy` stays `true` until the stream ends, silently blocking every other swarm (`1348`, `1380`, `1406` return with no feedback).
4. **SSE `error` events are ignored.** The server emits `emit("error", {...})` on failure (`server.py:1132`), but none of the four `onEvent` switches (`1273-1285`, `1353-1368`, `1384-1396`, `1415-1419`) handle `ev === 'error'`. An autopilot backend failure ends the stream with `lastAction === null`; the loop exits silently at `1295` while the HUD still reads "Autopilot Step 1/3".
5. **Stale snapshot after stop/restart** (`1560-1562`). `snapshot_ready` doesn't verify it belongs to the current run, so a capture requested before Stop can be consumed by a restarted autopilot with a new goal.

**Fix:** add a monotonic `state.autopilotRunId`; capture `const runId = ++state.autopilotRunId` in `toggleAutopilot`/`clearAll`; pass an `AbortController.signal` into `consumeSSE` and abort on stop/clear; ignore events when `runId !== state.autopilotRunId`; store the timeout id (`state.autopilotTimer`) and clear it on stop/clear; in `runAutopilotStep` bail if `state.busy`; add `else if (ev === 'error') { hudCounts.textContent = data.error || 'Swarm error'; }` to every handler (and stop autopilot on error).

---

## P2 — Polish

1. **`esc()` omits `'`** (`overlay.html:746-748`). Safe today because every attribute is double-quoted, but one single-quoted attribute later re-opens XSS. Add `'` → `&#39;`.
2. **`prefers-reduced-motion` misses all new rig animations** (`overlay.html:461-464`). `.hc-spin`, `.hc-flow-line`, `.hc-flow-arrow`, `.hc-needle` are not disabled; `studio.py:1646` already includes them. Add `.hc-spin,.hc-flow-line,.hc-flow-arrow{animation:none!important} .hc-needle,.hc-flow-arrow{transition:none!important}`.
3. **`ink_layer` wipes lasso halos** (`overlay.html:923`, `1276`, `1356`). `state.annotations = data.annotations || []` discards user-created lasso annotations. Merge instead (keep entries with `id` starting `lasso-`).
4. **`btnAskInk` crop rect can exceed the viewport** (`overlay.html:1532-1537`). `w: Math.max(120, x2-x1)/W` applied *after* clamping `x2` to `innerWidth` means a stroke near the right/bottom edge yields `x + w > 1`. Recompute `w = Math.min(W, x1 + Math.max(120, x2-x1)) - x1`.
5. **Card top clamp can place tall cards off-screen** (`overlay.html:956`). `Math.min(H - 220, …)` assumes cards are ≤ 220 px; cards run 350–500 px (`max-height: calc(100vh - 130px)`). Clamp after insertion: `Math.min(Math.round(slot.y*H), H - el.offsetHeight - 12)`.
6. **Resize doesn't re-clamp card positions** (`overlay.html:597`, `1136-1139`). Cards store px `left/top`; shrinking the window leaves them off-screen. Re-clamp each card in `resizeCanvas`.
7. **Leader-arrow Bezier math breaks on overlap** (`overlay.html:804-825`). When the card overlaps the anchor, `cardOnRight` flips while `sx`/`tx` are on the wrong sides, producing a backward-looping S-curve (`816-821`); vertically stacked card/anchor produces a straight horizontal bow through both. There is also no arrowhead (only a target ring), and `a.x` etc. are not guarded against `NaN` (a bad `anchor_rect` produces an invalid `d`). Fix: choose the start edge by the dominant axis from card center to anchor center, derive `dx`/`dy` from that axis, guard `Number.isFinite`, and add an SVG `<marker>` arrowhead.
8. **Hit-region reporting staleness/cleanup** (`overlay.html:609-635`, `1588`). Rects aren't clamped to the viewport (`620-623`), the 800 ms `setInterval` is never cleared, and mode-button detail changes (`1055`) aren't followed by `scheduleHitReport()`. Prefer a `ResizeObserver` + `MutationObserver` on `#cardsLayer`/dock, or at least clamp and refresh on those paths.
9. **`renderInsights` leaves a dangling `activePinPop`** (`overlay.html:1186`). It removes `.hc-pin-pop` nodes without setting `state.activePinPop = null`. Same in `clearAll` (`1242`).
10. **`clearAll` incomplete state reset** (`overlay.html:1231-1251`). Doesn't reset `autopilotGoal`, `autopilotStep`, `autopilotHistory`, `activePinPop`, or `state.agents`. `regionPins` also accumulate across repeated lasso runs (`1387` concatenates without clearing/region scoping).
11. **Paint performance** (`overlay.html:895-903`, `831-854`). Every pointermove redraws all strokes from scratch (O(total points)) without rAF or `getCoalescedEvents()`. Throttle to rAF and use `e.getCoalescedEvents?.()`. Also `drawStroke` (`865-873`) starts with `moveTo(pts[0])` then `quadraticCurveTo(pts[1], mid)` — a slight kink at the start; standard smoothing starts at the midpoint of `pts[0]`/`pts[1]`.
12. **Full-viewport PNG payload** (`overlay.html:1538`). `paintCanvas.toDataURL('image/png')` encodes the whole screen at devicePixelRatio (often several MB base64) across the native bridge. Crop to the stroke bbox + padding before encoding.
13. **`triggerFullScan` resets the HUD while another swarm is streaming** (`overlay.html:1430-1432`). `runScreenSwarm` then silently returns because `state.busy` is true (`1348`), leaving the first swarm writing into a cleared HUD. Guard the trigger with `state.busy`.
14. **Autopilot history off-by-one** (`overlay.html:1295-1305`). The final step is never pushed to `autopilotHistory`, and history `step` is 1-based while `step_index` sent to the server is 0-based (`1271`). Push before the `>= 2` check or use consistent indexing.
15. **Duplicate SVG IDs across cards** (`overlay.html:985`). Each `svg_inline` may define the same gradient/filter IDs; `url(#…)` resolves to the first card's defs. Namespace IDs (and their `url(#…)` references) per `card_id` during sanitization.
16. **`a.tag.length` assumes a string** (`overlay.html:781`). If `tag` is numeric, `tw` becomes `NaN` → `width="NaN"`. Use `String(a.tag).length`.
17. **Needle/spin `transform-origin:0 0` depends on rig authoring** (`overlay.html:187-189`). It is correct for current generated SVGs because they wrap the element in `<g transform="translate(cx,cy)">` (`iso_bench.py:232-233`, `597-599`), but any future rig without that wrapper will rotate around the viewBox origin. Document the contract or switch to `transform-box: fill-box; transform-origin: center` for needles and adjust the generator.
18. **Gauge value coercion** (`overlay.html:1012-1015`). `g.values[idx]` is not clamped to `[0,100]` and `val` could be a string; `-110 + (val/100)*220` then rotates past the dial stops. Coerce/clamp (covered in the P1-1 fix).


---

## Part 5 — Web Screen-Swarm Studio, Reader & Extension (22.1s, exit=0)


# Deep Review — `screen.html`, `reader.html` integration, extension

Static analysis of `screen.html` (1166 lines), `reader.html` header/SSE/race/mountCard sections, `extension/manifest.json`, `extension/content.js` (top 200 + `sanitizeSvg`), with `server.py` checked for the server contract. I did not run the app or Fireworks calls; findings below are from reading the code.

---

## P0 — Blocker

### P0-1. Localhost backend is CORS-open and unauthenticated → any website can read your screen
`server.py:477-481`, `server.py:994-1013`

`_cors()` sends `Access-Control-Allow-Origin: *` on every response, including `POST /api/capture-local-screen`, which captures the user's macOS screen and returns `preview_data_url` (full base64 image). There is no `Origin` check, no token, and `_read_json` accepts any caller. Any page the user visits can `fetch('http://127.0.0.1:8765/api/capture-local-screen', {method:'POST', body:'{}'})` and exfiltrate the screenshot. `do_OPTIONS` also preflights any origin successfully.

**Fix:** allowlist origins for CORS (`http://127.0.0.1:8765`, `http://localhost:8765`, and the extension origin `chrome-extension://<id>` if needed) and reject `Origin` headers that are not in the list for POST handlers. Additionally require a per-process random token generated at startup and injected into the HTML pages (or a same-origin `Sec-Fetch-Site: same-origin` check) for `/api/capture-local-screen` and the swarm endpoints. Do not send `Access-Control-Allow-Origin: *` from `_begin_sse()` (`server.py:935`) either.

### P0-2. `getDisplayMedia` stream has no track-ended handling, leaks on failure, and can run duplicate draw loops
`screen.html:581-607`

Three defects in the share lifecycle:

1. **No `track.onended` handler.** When the user clicks Chrome's "Stop sharing" bar, `state.shareStream` is still non-null, `drawLoop` keeps requesting frames forever, the frozen last frame stays on `bgCanvas`, and the status still reads `LIVE SHARE`. The capture indicator disappears but the app never knows.
2. **Double rAF loop on re-share.** `drawLoop` is identified only by `if (!state.shareStream) return` (`screen.html:596`). `startLiveScreenShare` calls `stopShareStream()` (sets `shareStream = null`) and then synchronously assigns the new stream before the old loop's next frame runs. The old loop sees a truthy `state.shareStream` and keeps running, so two loops draw concurrently.
3. **Leak if `play()` rejects.** If `await shareVideo.play()` throws (`screen.html:594`), the `catch` (`604-606`) only sets the status text. The stream stays live in `state.shareStream`, tracks are never stopped, and `shareVideo.srcObject` still holds it.
4. **`srcObject` never cleared.** `stopShareStream()` (`581-586`) stops tracks but does not set `shareVideo.srcObject = null`, leaving the decoder and frame buffers alive.

**Fix:**
```js
let rafId = 0, shareGen = 0;

function stopShareStream() {
  shareGen++;                       // invalidates any in-flight drawLoop
  if (rafId) { cancelAnimationFrame(rafId); rafId = 0; }
  if (state.shareStream) {
    state.shareStream.getTracks().forEach((t) => { t.onended = null; t.stop(); });
    state.shareStream = null;
  }
  shareVideo.pause();
  shareVideo.srcObject = null;
}

async function startLiveScreenShare() {
  stopShareStream();
  clearOverlay();                   // also stale ink/cards over a new share
  const gen = ++shareGen;
  try {
    const stream = await navigator.mediaDevices.getDisplayMedia({
      video: { frameRate: { ideal: 15 }, width: { ideal: 1280 }, height: { ideal: 800 } },
      audio: false,
    });
    if (gen !== shareGen) { stream.getTracks().forEach(t => t.stop()); return; } // raced
    state.shareStream = stream;
    stream.getVideoTracks()[0].addEventListener('ended', () => {
      if (state.shareStream !== stream) return;
      stopShareStream();
      document.getElementById('swarmStatus').textContent = 'SHARE ENDED';
    });
    shareVideo.srcObject = stream;
    await shareVideo.play();
    const drawLoop = () => {
      if (gen !== shareGen) return;
      if (shareVideo.videoWidth > 0) {
        bgCtx.drawImage(shareVideo, 0, 0, bgCanvas.width, bgCanvas.height);
      }
      rafId = requestAnimationFrame(drawLoop);
    };
    rafId = requestAnimationFrame(drawLoop);
    document.getElementById('swarmStatus').textContent = 'LIVE SHARE';
  } catch (err) {
    stopShareStream();
    document.getElementById('swarmStatus').textContent =
      err.name === 'NotAllowedError' ? 'SHARE CANCELLED' : `SHARE ERR: ${err.name}`;
  }
}
```
Also add `window.addEventListener('pagehide', stopShareStream)` so a tab close releases the capture. `drawDemoScene` (`screen.html:397`) should also reset the status text after stopping the share, and `startLiveScreenShare` should call `clearOverlay()` like `captureLocalMac` does (`screen.html:611`).

### P0-3. Unsanitized LLM/SSE SVG injected via `innerHTML` in `screen.html` and `reader.html`
`screen.html:888` (and `703`), `reader.html:1046`, `reader.html:1502`, `reader.html:1509`, `reader.html:1758`, `reader.html:1775`

Every SVG path in the web app is inserted raw:

- `screen.html:888` — `${card.svg_inline || ''}` inside `el.innerHTML`.
- `reader.html:1046` — `stage.innerHTML = svgStr` in `mountCard`.
- `reader.html:1502, 1509` — streaming `payload.svg`.
- `reader.html:1758, 1775` — race view `raw.svg` / `hc.svg`.

The server's `_compile_svg` goes through `render.py`, but the swarm output is model-generated text; a prompt-injected page or a future template regression could emit `<svg onload=...>` or `<script>`, and the race view deliberately renders a *raw LLM SVG*. `reader.html` has no sanitizer at all; `extension/content.js:748-790` does, which is the right idea — the web pages should share the same defense.

**Fix:** add one shared `sanitizeSvg(str) -> string` (based on `content.js:748-790`, hardened as noted in P1-8) in a small `sanitize.js` loaded by `screen.html` and `reader.html`, and route every SVG string through it before `innerHTML`. In `screen.html:869-960`, build the card DOM with `textContent` for all text fields (currently `esc()` is applied, but `svg_us` at line 883 is interpolated raw) and insert only the sanitized SVG via `insertAdjacentHTML` / `importNode`. Also add security headers in `server.py:_send` (`483-494`): `Content-Security-Policy: default-src 'self'; img-src 'self' data: blob:; object-src 'none'; base-uri 'none'` (inline scripts will require `'unsafe-inline'` until extracted), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`.

---

## P1 — High

### P1-1. SSE error events are silently dropped; UI sticks on "SWARMING…"
`screen.html:842-866`, `screen.html:1010-1075`, `server.py:1020-1046`

- `consumeSSE` (`screen.html:861-863`) only calls `onEvent` for events with `dataStr`, and each caller (`1021-1028`, `1048-1054`, `1067-1071`, `1088-1100`) handles only `agent_start|agent_done|ink_layer|insights|diagram_card|card_enrichment|region_ink|cu_action|swarm_done`. There is no `error` branch.
- `server.py:1044` emits `emit("error", {...})` on exceptions and then closes without emitting `swarm_done`. So `finishTelemetry` never runs, the status stays `SWARMING SCREEN…` / `CIRCLED REGION…` forever, and the error message is swallowed.
- Even on a clean close without `swarm_done` (connection drop, server restart), `consumeSSE` returns normally, `finally` clears `state.busy`, and the UI still claims to be swarming.

**Fix:** in `consumeSSE`, handle `event: error` by throwing `new Error(data.error || 'stream error')`; track a `sawDone` flag in each runner and set status to `INCOMPLETE — RETRY` (and re-enable the button) if the stream ends without `swarm_done`. Also add a `try/catch` to `runDeepen` (`screen.html:1062-1075`) — it has no `catch`, so a failed deepen is an unhandled promise rejection.

### P1-2. SSE parser loses multi-line `data:` and trailing events; no cancellation
`screen.html:842-866`

- Line 859: `dataStr += line.slice(5).trim()` concatenates multi-line `data:` fields with no separator (the SSE spec joins with `\n`; `reader.html:1497` does it correctly with `dataLines.join('\n')`). A JSON payload split across two `data:` lines becomes invalid and is silently dropped by `catch (_e) {}` at line 862.
- Line 853 splits only on `\n\n`; a CRLF stream (`\r\n\r\n`) would never dispatch. The server currently emits `\n\n` (`server.py:946`), but the parser should strip `\r` per line.
- The trailing buffer after `done` is discarded (no final `flush()`).
- `JSON.parse` failures are swallowed with no logging — a malformed event becomes invisible.
- No `AbortController`: pressing **Clear** (`screen.html:1129` → `clearOverlay`) or switching demo scenes does not cancel the in-flight swarm. The stream keeps emitting and `addCard`/`renderInsights` repopulate the cleared stage. The server also keeps burning tokens because `emit` silently ignores `BrokenPipeError` (`server.py:947-949`).

**Fix:** port the parser from `reader.html:1489-1554` (line-based, `join('\n')`, flush on empty line and on EOF); log parse errors with `console.warn`; keep a module-level `let abortCtl = null` per run and `abortCtl.abort()` in `clearOverlay()`, `drawDemoScene()`, and before starting a new run; pass `signal: abortCtl.signal` to `fetch`.

### P1-3. `ink_layer` replaces `state.annotations`, wiping the user's lasso halo
`screen.html:1023`, `screen.html:1090`, `screen.html:787`

When the user circles a region, `screen.html:787` pushes `{ style: 'halo', tag: 'Circled Region' }` into `state.annotations`. Then `runRegionSwarm` starts; if the server emits `ink_layer`, line 1023 does `state.annotations = data.annotations || []`, replacing the array and erasing the user's halo mid-analysis. The same wholesale replacement happens during autopilot (`1090`). Region pins are handled correctly with `concat` (`1050`); annotations should be too (or tagged with an `owner: 'swarm' | 'user'` field and merged).

**Fix:** keep user annotations in a separate array (`state.userAnnotations`) and render `[...state.userAnnotations, ...state.annotations]`, or merge by id: replace only entries whose `id` starts with the swarm prefix and preserve `las-*`.

### P1-4. Lasso/paint pointer handling: sticky lasso on short click, no `pointercancel`, mode read at `pointerup`
`screen.html:752-796`

- **Short click leaves state behind.** `pointerdown` in lasso mode sets `state.lassoPoints = [pt]` (`756`). On `pointerup` (`774`), the lasso branch only runs when `lassoPoints.length > 3`; a plain click (1–3 points) falls through without resetting `lassoPoints`. The next `pointermove` (hover, no button down) hits `766` (`state.mode === 'lasso' && state.lassoPoints.length`) and keeps appending points, drawing a lasso on hover; the next `pointerup` then fires a region swarm the user never requested.
- **No `pointercancel`.** If a pen/touch gesture is interrupted (palm rejection, OS gesture, window blur), `currentStroke` is never pushed or cleared and lasso points remain; `setPointerCapture` can also throw if the pointer is already released.
- **Mode read at release.** `pointerup` branches on the *current* `state.mode`, not the mode at `pointerdown`. Toggling mode while a stroke is active (e.g. via keyboard or a second pointer) can finalize a paint stroke as a lasso or vice versa.

**Fix:** capture `state.activePointer = { id, mode }` in `pointerdown`; ignore `pointermove` unless `e.pointerId === activePointer.id` (i.e. don't rely on capture alone); on `pointerup`/`pointercancel` always clear `lassoPoints`/`currentStroke` and branch on `activePointer.mode`; wrap `setPointerCapture` in `try`. Also gate `pointermove` on `e.buttons !== 0` for mouse.

### P1-5. Coordinate alignment: leader arrows and cursor go stale on resize; hard-coded header offset
`screen.html:683-701`, `screen.html:944`, `screen.html:1093-1094`, `screen.html:1903` (reader has resize, screen does not)

- `renderInkSvg` computes card leader-arrow start points from `getBoundingClientRect()` at render time (`687-689`), but `renderInkSvg()` is only called on add, drag, collapse, and clear — there is **no `resize` listener in `screen.html`** (contrast `reader.html:1903-1906`). After a window resize, card positions (stored as `%`) move while the SVG leader paths stay at the old pixel coordinates, so arrows point at empty space. The autopilot cursor transform (`1094`) is also in pixels from `sr.width/height` captured per event, so it's fine per-step but not re-projected on resize.
- `syNorm = (cr.top - sr.top + 28) / sr.height` (`689`) hard-codes the card header height as 28px. The header is `padding: 7px 9px` with 12px text — it is ~30–32px, and changes with font scaling/zoom, so the leader lands slightly off the header. Measure `el.querySelector('.hc-card-head').getBoundingClientRect()` instead.
- `renderInkSvg` mixes `stage.getBoundingClientRect()` (includes the 1px border, `screen.html:114-115`) with the SVG viewport, which is the padding box (inside the border, `119-120`). Offset is ~1px — minor, but use the SVG's own `getBoundingClientRect()` for exactness.
- The lasso/paint/ink layers themselves *do* align: all layers are `inset:0; width:100%; height:100%` inside a fixed `aspect-ratio: 16/10` shell (`112`), `#inkSvg` has `viewBox="0 0 1280 800" preserveAspectRatio="none"` (`307`), and `canvasPt` (`744-750`) maps pointer client coords into the canvas's own 1280×800 space. Since the aspect ratio matches, `preserveAspectRatio="none"` does not distort. Keep the 16/10 ratio locked if you ever change it, or switch the SVG to `preserveAspectRatio="xMidYMid meet"` and letterbox the canvas to match.
- `drag` captures `sr` once at `pointerdown` (`944`); if the stage resizes mid-drag the clamp is stale. Recompute `stage.getBoundingClientRect()` inside `pointermove`.
- `canvasPt` uses `r.width/r.height` of the paint canvas; correct even when CSS scales it. Good. Note canvases are fixed at 1280×800 backing store, so on HiDPI they are upscaled and soft — see P2-6.

**Fix:** add `window.addEventListener('resize', () => { renderInkSvg(); redrawPaint(); })` (and a `ResizeObserver` on `stage`); derive the leader anchor from the `.hc-card-head` rect; use `inkSvg.getBoundingClientRect()` as the reference frame.

### P1-6. `screen.html` has no reduced-motion support and no visible focus styles
`screen.html:7-251` (entire stylesheet), `screen.html:131-134`, `137-141`, `187-194`, `243-248`

`screen.html` contains **zero** occurrences of `prefers-reduced-motion`, `:focus-visible`, `aria-label`, `aria-live`, or `role=` (verified by grep). The page runs `hcDrawIn` stroke animations, infinite `hcSpin`/`hcFlow` on cards, `pulse` on running agents, a 320ms cursor transition, and a 900ms autopilot step loop (`screen.html:1109`) unconditionally. `reader.html:541-550` already has the reduced-motion block — mirror it.

**Fix:**
```css
@media (prefers-reduced-motion: reduce) {
  .hc-ink-draw, .hc-ink-fade, .hc-spin, .hc-flow-line, .agent-dot,
  .hc-card, #swarmCursor { animation: none !important; transition: none !important; }
  .hc-ink-draw { stroke-dashoffset: 0; }
  .hc-ink-fade { opacity: 1; }
}
:where(button, a, input, [tabindex]):focus-visible {
  outline: 2px solid var(--cobalt); outline-offset: 2px; border-radius: 8px;
}
```
Remove `outline: none` from `.prompt-input` (`screen.html:89`) or replace with a visible `:focus-visible` ring. In JS, check `matchMedia('(prefers-reduced-motion: reduce)').matches` and shorten/disable the autopilot pause and cursor animation.

### P1-7. Reader tablist is not keyboard-operable and lacks tabpanel semantics
`reader.html:582-588`, `reader.html:1803-1823`

`role="tablist"` with five `role="tab"` buttons, but no `aria-controls`, no `role="tabpanel"` on the views, all tabs stay in the tab order (no roving `tabindex`), and there is no ArrowLeft/ArrowRight/Home/End handling. Screen-reader and keyboard users get a list of tabs that don't announce what they control.

**Fix:** give each `.view` `role="tabpanel"` and `aria-labelledby` pointing at its tab id; set `tabindex="-1"` on unselected tabs and `tabindex="0"` on the selected one; add arrow-key handling in the click handler loop; give tabs `id`s and `aria-controls="view-…"`.

### P1-8. Extension SVG sanitizer has bypass gaps
`extension/content.js:748-790`

The sanitizer is a good defense-in-depth start, but:

- `dangerous` (`766`) misses `<use>`, `<animate>`, `<set>`, `<handler>`, and `<a>`. `<set attributeName="href" value="javascript:...">` or `<animate attributeName="onload">` can reintroduce handlers after the attribute pass; `<use href="https://evil/x.svg#...">` allows external loads/tracking.
- `href`/`xlink:href` check (`779-783`) only blocks `javascript:` and `data:text/html`. Block `data:` entirely for `href`/`src` (except `data:image/png|jpeg|webp` in `<image>` if needed) and block any non-`#` external URL in `<use>`.
- The attribute loop checks `name.startsWith('on')` on the lowercased name — good — but doesn't strip `xmlns:xlink` abuse or `style` with `url(...)` referencing external resources.
- `style` check (`784`) covers `javascript:` and `expression(`, which is fine for modern browsers but `url(data:text/html...)` is not caught.

**Fix:** after the attribute pass, run a second pass removing `animate, set, handler, use` with non-local href, and `<a>` entirely; reject any `href` not starting with `#`; prefer allowlisting tags (`svg, g, path, rect, circle, ellipse, line, polyline, polygon, text, tspan, defs, linearGradient, radialGradient, stop, clipPath, mask, title, desc`) and attributes (`d, x, y, x1, y1, x2, y2, cx, cy, r, rx, ry, width, height, viewBox, fill, fill-opacity, stroke, stroke-width, stroke-dasharray, stroke-dashoffset, stroke-linecap, stroke-linejoin, stroke-opacity, opacity, transform, class, data-step, data-role, font-size, font-family, font-weight, text-anchor, points, offset, stop-color, stop-opacity, id`). Also verify that every SVG mount in `content.js` goes through `sanitizeSvg` — line 986 is one call site; the earlier grep showed only one, which is good, but a second call site should be audited before adding more.

### P1-9. `modeTriggersSim` matches `"on"` as a substring
`extension/content.js:12`, `extension/content.js:107-110`

`SIM_KEYWORDS` includes `'on'`, and `modeTriggersSim` uses `lower.includes(kw)`. Any mode name containing the letters "on" — "Rotation", "Direction", "Operation", "Composition", "Conduction" — starts the spin/flow animation in the static mode. Use word boundaries: `new RegExp('\\b' + kw + '\\b').test(lower)`, and drop `'on'` or keep it only for exact-word matches.

---

## P2 — Polish (Emil design-eng + accessibility)

### Motion & interaction feel (`screen.html`)
- **No exit animation on cards/pins.** `addCard` animates in (`screen.html:163-166`, `959`), but close (`934`) and `clearOverlay` (`997`) call `.remove()` instantly. Animate out: add `.is-out { opacity:0; transform: translateY(4px) scale(0.98); }`, wait `transitionend` (or 160ms), then remove. Same for `.hc-pin-pop` (`988`).
- **Toolbar layout shift.** Toggling Paint opens `.swatch-row` (`screen.html:93-94`, `1120`), which inserts ~300px of controls and reflows the whole toolbar, pushing the prompt input and Clear button. Reserve the row's height or overlay it as a popover anchored to the Paint button.
- **Hover coverage is inconsistent.** Only `.btn` gets hover styles inside `@media (hover:hover)` (`screen.html:81-85`). `.nav-link` (`54`), `.hc-icon-btn` (`179`), `.hc-btn` (`201`), `.hc-pin` (`204`), `.swatch` (`95`), `.hc-step-pill` (`196`) have no hover feedback at all. Add subtle `background`/`border-color` changes (140ms ease) for each.
- **Active press feedback is good** (`.btn:active{scale(0.97)}`, `77`) — extend it to `.hc-icon-btn`, `.hc-pin`, `.swatch`, `.hc-step-pill`.
- **`#swarmCursor` first-show slide.** Transition is on `transform` (`140`); the first `is-show` animates from the initial `translate3d(50%,50%,0)` to the first step position, a 320ms swoop from center. Position before showing, or skip transition on first placement.
- **Backdrop-filter cost.** Sticky topbar `blur(12px)` (`37`) and cards `blur(14px)` (`160`) composite every scroll/frame. On low-end laptops this is measurable; reduce card blur or use an opaque surface (`rgba(255,255,255,0.98)`) and keep blur only on the topbar. Add `-webkit-backdrop-filter` for Safari.
- **Status text is not announced.** `#swarmStatus` (`323`) changes from READY → SWARMING → COMPLETE → ERR with no `aria-live`. Add `role="status" aria-live="polite"` to it and to `#agentList`'s container; make `.cur-tag` `aria-hidden="true"` (decorative narration).
- **Decorative/control ARIA.** Scene buttons (`281-283`) need `aria-pressed`; swatches (`292-295`) are 18px color-only buttons with only `title` — add `aria-label="Amber highlighter"`, `aria-pressed`, and a larger hit area (min 24×24, ideally 32×32); `.hc-icon-btn` collapse/close (`884-885`) need `aria-label="Collapse card"` / `"Dismiss card"`; `.hc-step-pill` needs `type="button"`.
- **Keyboard escape hatch.** Canvas lasso/paint is pointer-only; add `Escape` to `setMode('idle')` and a `tabindex="0"` + `aria-label` on the stage, or at minimum make the mode buttons toggle cleanly and document it. `#bgCanvas`/`#paintCanvas` have no fallback text.
- **Touch targets.** `.hc-icon-btn` 20×20 (`179`), `.swatch` 18px (`95`), `.hc-btn` ~22px tall (`201`), `.hc-pin` ~22px (`204`), `.hc-step-pill` ~20px (`196`), toolbar `.btn` ~28px (`73`). Bump interactive controls to ≥32px (44px on coarse pointers via `@media (pointer: coarse)`).
- **Contrast.** `--emerald #059669` on white ≈ 3.3:1 used at 9.5px (`.hc-us`, `178`) fails AA; amber `#D97706` with white text at 12px bold (`.btn.active`, `79`; `.hc-pin-num`, `210`) ≈ 3.1:1 fails AA; `--muted #78716C` at 9.5–10px (`232`, `247`, `46`) is borderline. Darken amber for text-bearing surfaces (`#B45309`), use `--ink-2` for the µs pill, and raise minimum UI font size to 11px.
- **Font weight 650** (`.hc-title`, `177`) snaps unpredictably across system fonts; use 600 or 700.
- **`esc()` doesn't escape `'`** (`screen.html:391-393`) — safe today because all interpolations use double-quoted attributes, but add `'` → `&#39;` before it bites.
- **Error states are raw.** `ERR: ${err.message}` (`625`, `1030`, `1056`, `1102`) and `SHARE CANCELLED` overwrite the same slot with no color, no retry affordance. Use a distinct `.is-err` color (`--vermilion`) and a Retry button for swarm failures.
- **`captureLocalMac` has no loading state or timeout** (`609-627`): the button stays clickable, no spinner, and a slow server leaves `CAPTURING MAC…` indefinitely. Disable the button while awaiting, add `AbortSignal.timeout(15000)`, and handle non-JSON error bodies (`r.json()` throws on HTML 500s).

### Reader integration (`reader.html`)
- **Voice input has no accessible name** (`reader.html:677`): placeholder only. Add `<label class="sr-only" for="voiceInput">` or `aria-label="Ask about this paragraph"`.
- **`hudDot` is color-only status** (`570`): add visually-hidden text or `aria-label` toggled with `.off`.
- **Race view interpolates server fields into `innerHTML`** (`reader.html:1754-1758`, `1770-1775`, `1788-1790`): `data.speedup`, `data.token_ratio`, `raw.tokens` etc. go straight into template literals. Use `textContent` / `esc()` even though they're expected to be numbers.
- **`streamExplain` error leaves a zombie card** (`reader.html:1555-1557`): the placeholder keeps the `STREAMING` pill and skeleton, only the body text changes. Set `kindPill.textContent = 'FAILED'` and remove the skeleton; on `done` it's removed correctly (`1517`).
- **Selection pill is `mouseup`-only** (`reader.html:1837`): keyboard selection (`Shift+Arrow`) and touch never open it. Also `selExplainBtn` has no `aria-expanded`/`aria-hidden` state. Consider `selectionchange` debounced, and dismiss on `scroll`/`keydown Escape`.
- **`runRace` doesn't abort on tab switch** — same missing `AbortController` pattern as P1-2.
- **Header link to Screen Swarm** (`578`) uses inline styles; move to the `.gallery-link` class with a modifier for consistency and hover/focus states.
- **Reduced-motion block** (`541-550`) is good; note it sets `transition-property: opacity, background-color, border-color, color !important` globally, which also kills any intentional transform-based feedback — acceptable, just be aware when adding new transitions.

### Extension manifest / content script
- **`manifest.json:1-21`** declares no `content_scripts`; injection is programmatic via `scripting` + `activeTab`. That's fine for on-demand use, but `host_permissions` only lists `http://127.0.0.1:8765/*` — confirm whether `background.js` (not read) performs the fetches. If `content.js` fetches `127.0.0.1:8765` directly from the page context, some sites' CSP (`connect-src`) can block it; route through the service worker via `chrome.runtime.sendMessage` to avoid page-CSP interference.
- **Init guard set too early** (`content.js:3-4`): `window.__honeycombMarginaliaInit = true` before the async IIFE finishes. If the first injection throws (e.g. during page load), subsequent injections no-op permanently. Set the flag after `ensureHost()` succeeds, or reset it in a `catch`.
- **No reduced-motion handling in the shadow stylesheet** (`content.js:178` transitions, walkthrough): add `@media (prefers-reduced-motion: reduce)` inside `buildShadowDom`'s `<style>` and disable the `WALKTHROUGH_MS` auto-advance.
- **Shadow host z-index 2147483000** (`content.js:125`) sits above fullscreen video and browser overlays; acceptable for an annotation layer, but it also intercepts nothing (`pointer-events:none`) — good. Confirm the drawer and cards restore `pointer-events:auto` only on interactive elements (they do at `174`).

---

## Summary of the highest-leverage fixes

1. **Lock down the localhost server** (origin allowlist + token + no wildcard CORS on capture/swarm) — `server.py:477-481`, `994-1013`.
2. **Rewrite the screen-share lifecycle** with generation counter, `track.onended`, `srcObject = null`, and `pagehide` cleanup — `screen.html:581-607`.
3. **Add one shared `sanitizeSvg`** and route `screen.html:888`, `reader.html:1046/1502/1509/1758/1775` through it; add CSP/nosniff headers.
4. **Fix `consumeSSE`**: handle `event: error`, `\r\n`, multi-line `data:`, trailing flush, and `AbortController` wired to Clear/scene switches; add a `catch` to `runDeepen`.
5. **Preserve user annotations** across `ink_layer`; add `resize` → `renderInkSvg()`; fix lasso `pointercancel`/short-click state; add reduced-motion and `:focus-visible` to `screen.html`.


---

## Part 6 — SVG Compiler, Quality Gate & Buildathon Readiness (34.1s, exit=0)


## Deep Review — Honeycomb Lens (render.py · svg_lint.py · README.md · swarm_eval_report.json)

**Verification method:** full read of `render.py` (1086 lines), `svg_lint.py` (244), `README.md` (99), `swarm_eval_report.json` (473); cross-checked against `iso_bench.py`, `iso_rigs_extra.py`, `screen.html`, `overlay.html`, `reader.html`, `server.py`, `swarm_engine.py`, `macos/HoneycombOverlay.swift`, `launch_overlay.sh`. Test counts (18+5 = 23), case count (56), and overview length (178 chars) were measured directly.

---

## P0 — Blocker

### P0-1. XML escaping is incomplete in two live paths: raw interpolation + illegal XML chars
- **`iso_bench.py:628`** — `>{v0}</text>` interpolates a gauge value from LLM JSON **without `.translate(esc)`**. `v0` is arbitrary JSON (`gvals[0]`), so a value like `"<5"` or `"A&B"` produces malformed XML; `ET.fromstring` in `svg_lint` then rejects the entire diagram and the UI's `innerHTML` injection (`overlay.html:985`, `reader.html:1046`) silently drops it. Fix: `{str(v0).translate(esc)}` (and mirror the `esc` used at `iso_bench.py:615,634`).
- **`render.py:7-12` + `render.py:1017`** — `_XML_ESC` escapes only `& < > "`. Two things are *not* escaped and are not currently stripped anywhere in the pipeline (`swarm_engine.py`, `server.py`, `decision.py` have no sanitizer):
  1. **XML 1.0 illegal control chars** (`\x00–\x08`, `\x0B`, `\x0C`, `\x0E–\x1F`): legal in JSON strings from a model, illegal in XML → `ET.ParseError`, so `lint_svg` fails and the SVG is unusable.
  2. **Lone surrogates** (JSON `\ud800`): `''.join(out).encode('utf-8')` at `render.py:1017` raises `UnicodeEncodeError` → HTTP 500 (and `decision.py:579` calls `.decode("utf-8")` with no `errors=`).
  Fix: build a single sanitizer `_clean(s)` that strips `[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]` and maps via `str.maketrans({..., "'": '&apos;'})`; apply it once to every incoming `term`, `title`, `body`, `stat`, `subtitle`, `icon`, gauge label/unit/values in `_render` / `_unpack_dict_fields` before any renderer sees them, rather than relying on each emit site.
- **On apostrophes specifically:** I audited every dynamic attribute in `render.py` (`render.py:962-970, 1006-1008, 869`, and all `f'...="{...}"'` sites) — **all dynamic attributes are double-quoted**, so the missing `'` mapping is *not* exploitable in the current output. It is still a P0-adjacent gap in the "complete escaping" contract: add `"'": '&apos;'` to `_XML_ESC` in `render.py:7-12`, `iso_bench.py:14-17`, `iso_rigs_extra.py:33-36` so any future single-quoted HTML embedding (`data-svg='...'`) cannot break, and so the audit finding in `swarm_eval_report.json:85-90` is actually closed.

### P0-2. Buildathon demo-video flow is an outline only, and omits the flow the rubric swarm explicitly flagged
- **`README.md:94-99`** lists 01–04 beats but there is **no video artifact or link anywhere in the repo**, and no duration/script guidance.
- The committed rubric critique **`swarm_eval_report.json:455-456`** explicitly says the submission lacks *"a video demo artifact"* and asks for *"a 60-second demo video showing first-run permission grants and a denial-recovery path"*. `README.md:96-98` has no permission-grant or denial-fallback beat.
- Demo step **`README.md:98`** ("draw a freehand red circle with ✎ Paint Ink → Ask Swarm About Ink") will **silently do something else** if the stroke array is empty: **`screen.html:1132`** calls `runScreenSwarm()` (full-screen) instead of telling the user, and the region bbox is normalized against hard-coded `1280/800` at **`screen.html:1140-1142`**, so on any other stage size the "Ask About Ink" region misaligns. The demo would look broken on a judge's machine.
- Fix: (a) add a `Demo Video` link/placeholder + 60–90 s timestamped shot list in `README.md:94-99` including the Screen Recording + Accessibility prompt and the no-Accessibility spotlight fallback; (b) change `screen.html:1132` to show a toast ("Draw ink first") instead of falling back; (c) derive the divisor from live canvas `clientWidth/clientHeight` at `screen.html:1140-1142`.

---

## P1 — High

### P1-1. Cache-key normalization inconsistencies (`render.py:1069-1086`)
- **Empty `meta` divergence:** `svg_for(..., meta=None)` with dict fields passes `None` when merged meta is empty (`render.py:1076`), but `svg_for(..., meta={})` or `meta={'theme': ''}` passes `_freeze(meta)` = `()` / `(('theme',''),)` (`render.py:1080, 1086`). All three render identical SVG but occupy three LRU slots (maxsize=512, `render.py:1057`). Same for `meta={'theme': 'general'}` vs `None` (`render.py:927` treats them identically). Fix: normalize in one place — `frozen = _freeze(meta) if meta else None`, and drop keys whose value is falsy/equal to default before freezing (or canonicalize via a single `_normalize_meta()`).
- **`term` not normalized:** `term=None` and `term=''` render identically (`render.py:949`) but get different keys; `term=123` vs `'123'` likewise. Fix: `term = '' if term is None else str(term)` before the cache call.
- **`kind` not normalized:** `'compare'` and `'COMPARE'` both fall through to `_KIND_BADGE['FLOW']` / `_render_flow` (`render.py:955, 994`) but cache separately. Fix: `kind = str(kind).upper()`.
- **`_freeze` crash surface (`render.py:1020-1027`):** `sorted(obj.items())` raises `TypeError` on mixed-type keys; a `set` or other unhashable value is returned unchanged and then `lru_cache` raises `TypeError: unhashable type`. Since `meta` comes from JSON/LLM, a stray value type can 500 the endpoint. Fix: freeze unknown containers to `repr`, and wrap key sort with `key=lambda kv: str(kv[0])`.
- Also note `_render_cached` is safe for threads (CPython `lru_cache` lock), but concurrent cold misses compute duplicates — acceptable.

### P1-2. Accessibility: hard-coded `id="title"`/`id="desc"` collide when SVGs are inlined
- **`render.py:1007-1010`** emits `aria-labelledby="title desc"` with `<title id="title">` / `<desc id="desc">`. But consumers inject the SVG **inline into the HTML DOM**: `overlay.html:985`, `reader.html:1046, 1502, 1509, 1775`, `gallery.html:1079`. In HTML, `id` is document-global, so the second and later SVG cards all get duplicate `id="title"`/`id="desc"`, and every card's `aria-labelledby` resolves to the **first** SVG's title/desc — screen readers announce the wrong diagram.
- Fix: give each SVG a unique suffix (e.g. `hashlib.blake2b(svg_body, digest_size=4).hexdigest()` → `id="title-3fa1"`, `aria-labelledby="title-3fa1 desc-3fa1"`), or have the client rewrite IDs on insert. Also add `xml:lang="en"` on the `<svg>` root (`render.py:1006`).
- Interactive cards (`<g class="hc-node" data-step=…>` at `render.py:318, 390, 446, 498, 560, 659, 719, 740, 757, 797, 890`) are drag/click targets in `overlay.html`/`reader.html` but have no `tabindex`/`role`/keyboard handler — pointer-only interaction.

### P1-3. `svg_lint.py` coverage gaps (it passes things that are visibly wrong)
| Gap | Location | Fix |
|---|---|---|
| Bounds check ignores `text-anchor="middle"/"end"` — only the anchor point is tested, so right-edge text overflow is invisible | `svg_lint.py:187-202` | Estimate width (`len * font-size * 0.6`, mono `0.6`, sans `0.55`) and adjust by anchor; flag if rendered extent leaves `[0, vb_w]` |
| Only `<text>` is bounds-checked; `<rect>/<circle>/<polygon>/<path>/<line>` can sit outside the viewBox | `svg_lint.py:212-232` | Check `x/y/width/height`, `cx±r`, polygon point extents |
| `<tspan>` with its own `x/y/dx/dy` is never bounds-checked (only `itertext()` is used) | `svg_lint.py:187-209` | Walk `tspan` children in the same block and apply `dx/dy` |
| Transform parser only handles `translate()`; `scale/matrix/rotate` silently ignored | `svg_lint.py:15, 48-56` | Parse `matrix`/`scale` or treat unknown transforms as "unverifiable" and flag |
| Security: only `<script>`, `on*`, `javascript:` | `svg_lint.py:159-168` | Also ban `<foreignObject>`, `<animate*>` event attrs, external `href`/`xlink:href` (`http`, `//`), `<use>` external refs, `<image>` with remote URLs, `<style>` containing `@import`/`url(` |
| a11y: doesn't verify `aria-labelledby` tokens actually resolve, and doesn't detect duplicate `id="title"`/`id="desc"` | `svg_lint.py:136-157, 239-242` | Parse `aria-labelledby` tokens, check each resolves to exactly one non-empty element, and reject duplicate `id` values |
| Numeric-token scan (`NaN/None/inf`) skips `data-*`, `style`, and attributes like `letter-spacing`/`font-weight` | `svg_lint.py:14, 19-24, 171-173` | Also scan `style` and `data-*` values for `_BAD_NUM_RE` |
| Invisible-element check misses `fill="transparent"`, `opacity<=0` on `<text>`, and `<text>` with empty content | `svg_lint.py:220-232` | Add `transparent` and check `opacity` on all elements |
| `_TRANSLATE_RE` doesn't accept scientific notation (`translate(1e2,0)`) | `svg_lint.py:15` | Add `[eE][+-]?\d+` to the number pattern |
| Does not check illegal XML control chars explicitly (ET catches them, but message is opaque) | `svg_lint.py:92-95` | Pre-scan for `[\x00-\x08\x0b\x0c\x0e-\x1f]` and report the offending char code |

### P1-4. Layout bounds: three overflow/overlap paths that `svg_lint` cannot catch
- **Subtitle overflow (`render.py:964-965`):** truncation is `72` chars at `font-size="11.5"` starting at `x="20"`. Sans average glyph ≈ 6.2 px → 72 chars ≈ 446 px, wider than the 400 px inner width (`_INNER_W`, `render.py:20`) and the 440 px canvas. E.g. a subtitle of uppercase text will clip off the right edge. Fix: wrap with `_wrap(subtitle, 60)` and emit one/two lines (adjust `header_bottom`), or shrink font / cap at ~58 chars.
- **Stat pill vs. title collision (`render.py:294-299` vs `render.py:313, 343, 753-763, 793-809, 886-902`):** when a stat exists, title is wrapped to 26 chars at 13.5 px semibold (≈ 26 × 7.4 = 192 px → ends at `64 + 192 = 256`), while a 24-char stat pill has `pw = 24*6+16 = 160` → `px = 408 - 160 = 248` (`render.py:295-296`). They overlap by ~8–10 px in the same vertical band (`y+10..y+28` vs baseline `y+26`). Fix: compute `pw` from actual glyph estimate and clamp title wrap limit dynamically: `title_lim = max(12, int((px - 72) / 7.4))`.
- **Compare legend collision (`render.py:423-427`):** left label is up to 18 chars + `": "` + raw number (mono 10.2 px ≈ 6.1 px/char) starting at `x=48`; right label is `text-anchor="end"` at `x=404`. Two 18-char labels plus numbers can meet/overlap near `x=225`. Fix: wrap `l0`/`l1` to ~12 chars or reduce font to 9.5 and truncate the combined string.
- Minor: branch outcome label pill is fixed 48 px (`render.py:472, 475`) with up to 8 uppercase mono chars; wide glyphs (`W`, `M`) at 9 px bold can exceed 48 px. Use `max(48, len(lbl)*6.2+12)`.

### P1-5. Buildathon compliance: honesty & permissions disclosure gaps
- **Metrics not backed by the committed evidence file:** `README.md:90` states *"every metric reported above and in `swarm_eval_report.json` comes from live measured runs."* But the table rows **`README.md:76`** (2.40 s, 4.35×, 1,057.4 tok/s, 5 ink + 3 cards), **`README.md:77`** (2.09 s, 1.49×), and **`README.md:79`** (192 ms = 140 + 52) appear **nowhere in `swarm_eval_report.json`**. Rows 78, 80, 81 *are* verifiable (report: `total_wall_ms 9659.4`, `parallel_speedup 4.62`, `total_tokens 41532`, `aggregate_tok_per_s 762.8`, `svg_lint_clean 16`, `scenarios_total 16`; `new-results.json` has 56 `"term"` entries; 23 `def test_` across the two test files). Fix: either add a `"live_screen_swarm"`, `"autopilot"`, and `"native_capture"` section to `swarm_eval_report.json` with raw timings, or footnote those three rows as "local run — not included in committed report".
- **Model-routing claim not attributable:** `README.md:78` says *"Nexus Auto dynamically routed across `deepseek-v4p1-flash-1214-ultrafast` & `glm-5p3`"*. The report only lists aggregate `models_used` (`swarm_eval_report.json:4-7`) and no per-agent model field in `wave_a` results (`swarm_eval_report.json:19-48` etc.) or `wave_c`; all 16 `wave_b` scenarios are `deepseek` only (`:227` … `:437`). Fix: record `"model"` per agent result in `nexus_build_swarm.py` (the engine already tracks `self.models`, `swarm_engine.py:1001`) and cite which agents used `glm-5p3`.
- **"Caught real bugs" caveat:** `README.md:59, 97` claims the audit caught real bugs, but two of six wave-A audits were run on **truncated source** (`swarm_eval_report.json:105` "Truncated source prevents verifying…", `:151` "Source is truncated mid-file"). The findings are still real; add a one-line note that audits are static/truncated-input reviews.
- **Permissions & privacy disclosure incomplete (`README.md:85-90`):**
  - No disclosure that **full-screen PNG captures and OCR text are sent to `api.fireworks.ai`** (`swarm_engine.py:36, 376, 760`) — this is the single most important privacy fact for a screen-reading tool. Add: "Screen pixels (base64 PNG) and OCR text are transmitted to Fireworks Nexus; nothing is stored locally except the gitignored `.env` key."
  - `README.md:87` names **`CGPreflightScreenCaptureAccess`**, which does **not appear in `macos/HoneycombOverlay.swift`** (grep shows only `SCShareableContent.excludingDesktopWindows` at `:64` and `AXIsProcessTrustedWithOptions` at `:392`). Either call `CGPreflightScreenCaptureAccess()`/`CGRequestScreenCaptureAccess()` for the explicit prompt the README describes, or correct the README to say ScreenCaptureKit triggers the prompt implicitly.
  - Add browser **`getDisplayMedia` permission** (`screen.html:591`) and note the overlay's `.readOnly` sharing behavior (`HoneycombOverlay.swift:463`) as a deliberate transparency choice.

---

## P2 — Polish

1. **Apostrophe mapping** — `render.py:7-12`, `iso_bench.py:14-17`, `iso_rigs_extra.py:33-36`: add `"'": '&apos;'` (defense-in-depth; see P0-1).
2. **`_wrap` measures code points, not glyphs** — `render.py:110-144`: CJK/emoji/wide uppercase break the 46/23-char budgets; hard-wrapped unbreakable tokens also inflate card height beyond the `+ 5 + 12` padding math only by line count, not width. Consider a width-aware `_wrap` with a glyph-width table (`emoji/CJK ≈ 2`, else `1`).
3. **Silent token dropping** — `render.py:717-718`: `if cx + tw > 408: break` discards remaining PARTS tokens with no ellipsis/"+N". Append a `+N` chip.
4. **Compare bar rounding** — `render.py:411-412`: `w0 = max(24, min(bar_w-24, round(bar_w*v0/total)))` is fine, but `w1` can go to 22 px; add a minimum `w1` guard and a `total <= 0` guard (already implied by `v0,v1>0` in `_extract_compare_pair`, `render.py:241`).
5. **`_render_parts` URL separator heuristic** — `render.py:725`: `sep = '://' if i == 0 else ('?' if i == n - 2 and '=' in tokens[-1] else '')` is fragile for token lists that aren't a URL (e.g. `https`, `foo`, `bar` renders `https://foo?bar`). Gate on `is_url` shape more strictly (e.g. `tokens[0] in ('http','https')` and second token contains `.`).
6. **`svg_lint._is_prose_text`** — `svg_lint.py:59-71`: 2–3-word body copy at <10 px bypasses the prose floor; consider `len(txt) > 24 and (len(words) >= 4 or txt.endswith(('.', '?', '!')))`.
7. **`svg_lint` font floor vs. actual use** — render emits `font-size="8.5"` in `iso_bench.py:596,625,628,636,650` and `svg_lint.py:206` floor is `< 8.5` (exactly 8.5 passes). If you raise the floor to 9, update those rigs together.
8. **`gallery.html` 56-case claim** — `README.md:39` matches `new-results.json` (56 entries); `results.json` has 62 entries (older set) — consider deleting or labeling `results.json` so judges don't see two counts.
9. **`launch_overlay.sh:17-27`** — compiles only if binary missing or older than source; `macos/HoneycombOverlay` is gitignored (`.gitignore` "Compiled native macOS binary"), so a fresh clone compiles with `swiftc -O -parse-as-library` (good). Add a check for `xcrun --find swiftc` and print the Xcode CLT install hint on failure.
10. **README line 6 overview** — measured **178 characters** including backticks, within the 180-char limit ✓. Note that if the submission form strips backticks or counts the Markdown blockquote, re-check in the form; also "Apple Vision" in the first sentence may read as macOS-only to cross-platform judges — the next sentence could name `/screen` as the fallback.

---

### Summary of verified-OK claims
- 180-char overview: **178 chars** ✓ (`README.md:5-6`)
- 26/26 agents, 9.66 s, 4.62×, 41,532 tokens, 762.8 tok/s, 16/16 lint-clean: all match `swarm_eval_report.json:8-15, 202-208` ✓
- 23 unit tests: 18 in `test_doe.py` + 5 in `test_swarm.py` ✓
- 56 benchmark cases: `new-results.json` has 56 `"term"` entries ✓
- `model="auto"` / `reasoning_effort="none"` only, no hardcoded model IDs in runtime paths ✓ (`swarm_engine.py:871-873, 1001-1002`; `server.py:539, 627-629`)
- `svg_lint` is wired into all compile paths ✓ (`swarm_engine.py:367`, `server.py:865, 890`, `nexus_build_swarm.py:184`)
