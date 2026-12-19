# Canvas offline evaluation harness

`canvas_eval.py` is the repeatable, offline evaluation harness for the
Intelligent Canvas plan (`docs/HONEYCOMB_INTELLIGENT_CANVAS.md`). It replays
deterministic fixture streams against:

- the **baseline** legacy stream (flag-off behaviour),
- a **fixture reference** stream that proves each fixture's expectations are
  internally consistent, and
- the **candidate** pipeline: the real feature modules when they are present
  on disk, imported lazily and run against deterministic fake model chunks.

Offline replay never falls through to a real screen capture, a real model, or
the network. The whole run is wrapped in `OfflineGuard`, which replaces
`socket.socket`, `socket.create_connection`, `socket.getaddrinfo`,
`subprocess.Popen`, `subprocess.run`, `os.system`, and (when imported)
`urllib.request.urlopen` / `http.client.HTTPConnection` with functions that
raise `OfflineViolation` and record the attempt. A recorded attempt makes the
run exit `3`. The report records `offline: true`, `network_blocked: true`,
`capture_used: false`, `model: null`, and `offline_guard_attempts`.

## Running

```sh
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval --json
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval --case cache-race
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval \
  --case cache-race --case flash-attention --repetitions 120
```

Flags:

| Flag | Meaning |
|---|---|
| `--offline` | Required. Live capture/model runs are not implemented; omitting it exits `2`. |
| `--compare` | Also run the baseline legacy replay and emit `baseline` + `comparison`. Without it only `fixture_reference` and `candidate` run. |
| `--cases DIR` | Fixture directory (default `fixtures/canvas/eval`, relative paths resolve from the repository root). |
| `--case ID` | Run only this case id. Repeatable. Unknown ids exit `2`. |
| `--json` | Print the full JSON report to stdout and nothing else. |
| `--repetitions N` | Warmed measured repetitions per case per run (default `120`, above the plan's `100` target). Passing `<100` adds a warning. |
| `--warmups N` | Unmeasured warmup repetitions per case per run (default `2`). |
| `--root DIR` | Directory used to detect candidate modules (default: directory containing `canvas_eval.py`). Useful for testing missing/stub modules. |

Exit codes:

- `0`: fixtures are valid and the run completed. Candidate capabilities may be
  missing/off, and candidate cases may pass, fail, or be blocked; all of that is
  reported, not an exit error.
- `2`: invalid fixtures, missing cases directory, unknown `--case`, bad CLI
  usage, missing `--offline`, or a fixture whose scripted reference stream fails
  its own expectations (fixture self-consistency failure).
- `3`: harness error or an offline-guard violation.

With `--json`, fatal errors (exit `2`) still print a JSON object
`{"schema": ..., "errors": [...], "exit_code": 2}`.

## What is measured and how

Each fixture has a scripted **baseline** stream and a scripted **candidate
reference** stream. Both are lists of client-side events with `at_ms` offsets
from gesture release:

`gesture_release`, `ack`, `scene_update`, `placement`,
`legacy_quick_object`, `legacy_card`, `recovery`, `error`, `timeout`,
`swarm_done`, `swarm_error`, `full_scan`, `cancel`.

For synthetic replay, the replay driver behaves like the client:

- Events are processed in `at_ms` order. The observed client timestamp for an
  event is `max(at_ms, previous_observed) + measured_local_processing_ms`, so
  the timings are client-style and include real local decode/validation/lint
  work, while the model/network latency is the deterministic fixture schedule.
- Stage timestamps are relative to `gesture_release`:
  - `acknowledgement`: first `ack` event (a spinner or pulse counts only here).
  - `first_useful_sentence`: first non-empty answer text (plan answer, legacy
    text, or recovery prompt).
  - `first_working_control`: first plan revision where a control (`stepper`,
    `swap`, `select`) has all its referenced parts present.
  - `final_stable_placement`: the final revision, or the placement event that
    follows it when the client has applied placement.
  - `svg_compilation`: for replay, the measured local time to parse/lint each
    compiled variant (`replay_local_svg_processing`); for real candidate
    modules, the measured `compile_variants` time (`offline_module_measured`).
  - `layout`: for replay, the measured local time to validate placements and
    overlaps (`replay_local_placement_check`); for real candidate modules the
    JavaScript layout solver is detected statically but not executed by the
    Python harness, so this stage is reported `unavailable` with `samples: 0`
    and placement expectations are recorded as **blocked**, not failed.
- Each stage reports `samples`, `median`, `p95` (nearest-rank), `min`, `max`,
  and `source`. Repetitions default to 120 warmed runs per case per run, so
  every populated local stage has at least 100 samples.
- Outcome counts (`completed`, `failed`, `timeout`) include failed and timed
  out repetitions. A stream without a terminal event, or with a `timeout` /
  `cancel` event, counts as `timeout`.

Synthetic replay timings are separated from real module timings by
`timings.source` (`synthetic_replay` vs `offline_module_measured`) and by each
stage's `source`. Live model output is not part of this harness; the report
always records `model: null`.

## Capabilities and candidate modules

`capabilities` reports each expected module:

- `contract` (`canvas_contract.py`): probes `validate_plan`, `validate_scene`,
  `validate`, `validate_response`.
- `planner` (`canvas_planner.py`): probes `stream_plan`, `plan_scene`, `plan`.
- `render` (`canvas_render.py`): probes `compile_variants`, `compile_scene`,
  `compile`.
- `layout` (`canvas_layout.js`), `runtime` (`canvas_runtime.js`), `dock`
  (`lens_dock.js`): detected statically by filename and known export symbols;
  not executed by the Python harness.
- `server_canvas` (`server.py`): inspected statically (no import, to avoid
  side effects) for `HONEYCOMB_CANVAS`, `canvas_v1`, `stream_canvas`,
  `/api/canvas`.

The candidate pipeline requires `canvas_contract.py` and `canvas_planner.py`.
If they are missing, or the planner has no callable entrypoint, or a module
raises during import, the pipeline is reported as `off` with
`missing_capabilities` and each candidate case is `unavailable`; the run still
exits `0`. `canvas_render.py` is optional: without it, plan checks run but SVG
compilation is not measured.

When the pipeline runs, the harness supplies a deterministic `FakeModelClient`
implementing `stream_json(messages, on_delta)` (plus `stream`, `complete`,
`__call__`) over the fixture's `model_chunks`. It builds a planner-shaped
context (`question`, `blocks`, verified `selection` with `crop` and
`ocr_blocks`, `flags`, `prior`, `request_id`), calls the planner with an
`on_prefix` callback, validates the final plan through the contract module,
and compiles variants through the render module. Module exceptions are caught,
recorded in `observation.exceptions` and `timings.exceptions`, counted as
failures, and never crash the run.

Candidate case statuses:

- `passed`: all checks passed.
- `blocked`: all executed checks passed, but at least one check (typically
  layout) could not be executed offline.
- `failed`: at least one check or forbidden failure mode failed.
- `unavailable`: candidate pipeline is off.

## Report format

Top-level JSON (`schema: "honeycomb.canvas.eval.report/1"`):

- `harness`: version, `mode: "offline_replay"`, offline flags, `model: null`,
  git revision (read from `.git` without subprocess), platform, machine, Python
  version, repetitions, warmups, target repetitions, cases directory, case
  filter, compare flag, `offline_guard_attempts`.
- `capabilities`: per-module detection/import state and `pipeline` status.
- `cases`: fixture metadata (id, title, category, variant_of/kind, trigger,
  question, viewport, display, selection, source block count, expected mode,
  failure mode ids, stream lengths).
- `fixture_reference`: scripted candidate stream evaluated against each
  fixture's expectations. Its failures are fixture errors (exit `2`).
- `baseline`: legacy replay evaluated against the same expectations (when
  `--compare`).
- `candidate`: real pipeline results (when modules exist) or explicit `off`
  reporting.
- `comparison`: per-case baseline/candidate status, failure flag ids, failed
  check ids, and per-stage median deltas (when `--compare`).
- `warnings`, `errors`, `exit_code`.

Each case result contains:

- `status`, `outcome`, `checks` (`{id, ok, detail}`), `failures` (failed
  checks), `blocked` (blocked checks), `failure_flags` (detected named failure
  modes with detail), `observation`, and `timings`.
- `observation` is raw evidence: final plan, parts, variants (including SVG and
  per-variant lint results), placement, placement overlaps, controls, legacy
  events, source references, unknown source refs, visible text, raw event
  list, event counts, ignored/after-final event counts, plan shape issues,
  exceptions, timeout/error flags, and outcome.

Comparing baseline vs candidate: run with `--compare --json` and read
`comparison.per_case[id]` (`baseline_status`, `candidate_status`,
`baseline_failure_flags`, `candidate_failure_flags`, failure check ids) and
`comparison.timings[id][stage]` (`baseline_median`, `candidate_median`,
`delta_ms`). Compare only runs over identical fixture inputs; synthetic replay
timings are schedule-driven, so candidate module medians are only comparable to
baseline on the same fixture set and should be read alongside their `source`.

## Failure modes encoded in fixtures

The detector registry in `canvas_eval.py` maps each fixture failure id to a
concrete observation check:

| Id | Catches |
|---|---|
| `timeline_regenerated` | A "where/which line" mark question regenerated a scene/timeline. |
| `no_interleaving` | Cache scene lacks steppable event interleaving or two lanes. |
| `actual_execution_claim` | Text claims the illustrative interleaving actually happened. |
| `no_source_highlight` | Required source blocks are not referenced. |
| `mutates_source` | Source edit operations or claims of editing source. |
| `unlabeled_stack` | Memory-transfer scene misses required HBM/SRAM/Output/local labels. |
| `invented_measurements` | Numeric measurements with units/speedups not in the source text. |
| `measured_attention_weights` | Masked positions presented as measured attention weights. |
| `no_future_mask` | Matrix scene lacks mask, row select, token-4/future marking. |
| `hidden_return_path` | Closed cycle has no directed path back to the evaporator. |
| `heat_refrigerant_confusion` | Evaporator/condenser heat directions or terms confused. |
| `invented_anchor` | Unknown anchor, anchor where none expected, or anchor on unreadable/ambiguous input. |
| `invented_source_ref` | Part or anchor references an unsupplied source block. |
| `diagram_quota_fill` | Quiet/recovery input produced scene/mark/legacy diagram content. |
| `covers_source` | Placement rectangle overlaps a protected source block. |
| `shrinks_labels` | Placement or SVG font size below the readable floor. |
| `silent_drop` | Non-quiet request has no visible answer/label/recovery prompt. |
| `stale_actionable_diagram` | Timeout/error/recovery left an actionable diagram or control. |
| `invalid_operation_rendered` | Final plan keeps an unknown operation. |
| `duplicate_output` | Multiple final revisions, or legacy output alongside a scene. |
| `full_screen_scan_on_click` | Click/tiny circle selection triggered a full-screen scan. |
| `no_working_control` | Required control never became usable. |
| `no_dock_fallback` | Dense screen with no legible placement and no dock fallback button. |
| `timeout` | Stream ended without a terminal event. |
| `crash` | Runner or candidate module raised an exception. |

## Adding a fixture case

Add a JSON file to `fixtures/canvas/eval/`:

```json
{
  "schema": "honeycomb.canvas.eval.case/1",
  "id": "my-case",
  "title": "Short description",
  "category": "code",
  "trigger": "circle",
  "question": "What does this do?",
  "viewport": {"width": 1440, "height": 900, "scale": 2, "ui_scale": 1.0},
  "display": {"id": "builtin", "scale": 2},
  "selection": {"x": 0.2, "y": 0.3, "w": 0.4, "h": 0.2},
  "source_blocks": [{"id": "o1", "text": "...", "x": 0.2, "y": 0.3, "w": 0.4, "h": 0.02}],
  "expect": {
    "mode": "mark",
    "anchor": "o1",
    "basis": "source",
    "answer_regex_all": ["..."],
    "required_ops": [],
    "forbidden_ops": ["event", "stepper"],
    "max_parts": 0,
    "variant_required": false,
    "layout": {"allow_dock_fallback": false, "require_no_overlap": true, "min_label_px": 10},
    "forbidden_failures": ["invented_anchor", "crash"]
  },
  "failure_modes": [{"id": "invented_anchor", "description": "..."}, {"id": "crash", "description": "..."}],
  "streams": {
    "baseline": {"events": [{"at_ms": 0, "type": "gesture_release"}, "..."]},
    "candidate_reference": {"events": ["..."]}
  },
  "model_chunks": ["{\"v\":1,..."]
}
```

Guidelines:

1. `source_blocks` use normalized display coordinates; ids are unique and
   referenced anchors/parts must use supplied ids. Set `"unreadable": true` and
   leave blocks empty for unreadable crops.
2. `expect` supports `mode` (`quiet`, `mark`, `answer`, `scene`, `recovery`,
   `legacy`), `anchor` (`any`, `none`, `selection`, or a source id), `basis`,
   `answer_regex_all` / `answer_regex_any` / `answer_forbidden_regex`,
   `required_ops` / `forbidden_ops`, `required_parts`
   (`{op, label_regex, effect, sources, refs}`), `min_parts` / `max_parts`,
   `required_sources`, `required_labels`, `variant_required`,
   `svg_lint_required`, `layout`, and `forbidden_failures`.
3. Optional `runtime` adds behaviour checks:
   - `{"kind": "event_sequence", "events": [...], "swap": [a, b], "initial":
     "old_value", "outcomes": {"default": "stale_value", "swapped":
     "cache_empty"}, "step_sources": {...}}` simulates observe/clear/
     put_observed/put_new effects and swap ordering from the plan's parts.
   - `{"kind": "matrix", "selected_row": 3, "unavailable": ["token 4",
     "token 5"], "row_control": "select"}`.
   - `{"kind": "closed_cycle", "cycle_nodes": [...], "return_to": "evap",
     "required_terms": ["heat", "refrigerant"]}`.
4. `streams.baseline` models the legacy flag-off path (legacy quick object,
   card, placement, done). `streams.candidate_reference` is a scripted
   contract-shaped SSE stream: partial `scene_update` revisions (`final:
   false`), exactly one `final: true` revision with compiled variants, an
   optional client `placement` event, and `swarm_done`. For recovery/timeout
   cases use `recovery`/`timeout` events.
5. `model_chunks` is the deterministic raw model output split into chunks
   (including split escape sequences); malformed/truncated chunks are allowed
   as fixture data.
6. Variants of an existing case add `"variant_of": "<base-id>"` and
   `"variant_kind": "renamed" | "shuffled" | "mixed" | "viewport"`. Renamed and
   shuffled variants must keep the same expected behaviour with different
   symbols and source block order.
7. The scripted reference stream must pass its own expectations; otherwise the
   harness treats the fixture as invalid (exit `2`). Run
   `python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval --json`
   after editing.

Replay scripts/data used by the tests live in `tests/canvas/replay/`:
`split_json_chunks.json`, `malformed_truncated.json`,
`malformed_unknown_op.json`, `duplicate_events_script.json`,
`timeout_script.json`, and the invalid fixture cases under
`invalid_fixtures/`. Add a script there when testing a new stream failure mode
and reference it from `test_canvas_eval.py`.

## Tests

```sh
python3 -m unittest -q test_canvas_eval
python3 -m unittest discover -q
python3 canvas_eval.py --offline --compare --cases fixtures/canvas/eval
```

`test_canvas_eval.py` asserts: JSON schema and stage sources, determinism
across runs (ignoring measured timings), exit codes for valid/invalid fixtures
and CLI errors, fixture coverage (plan cases, renamed/shuffled variants,
malformed streams, duplicate revisions, timeout), explicit `off` reporting when
candidate modules are missing, stub candidate pipelines (including module
exceptions), and that offline runs attempt no network, subprocess, or capture.

## Current status and known integration notes

At the time this harness was written, parallel workers had landed
`canvas_contract.py`, `canvas_planner.py`, `canvas_render.py`,
`canvas_contract.js`, and `lens_dock.js`. Running the harness against the
repository root reports the real candidate pipeline:

- 22/22 fixture reference cases pass; baseline legacy replay fails all 22.
- The candidate Python pipeline runs on all 22 fixtures. Cases that require
  placement are reported `blocked` because the JavaScript layout solver is only
  detected statically by this Python harness (and `canvas_layout.js` had not
  landed yet).
- Two causal-mask fixtures fail in the renderer with
  `CanvasRenderError: parts[6] mask must reference a matrix first`. The current
  `canvas_contract.py` validates `mask` references as node-only, while
  `canvas_render.py` requires `mask.refs == [matrix_id, row_node_id]`. This is
  an A/C integration mismatch to reconcile; the harness reports it as a
  candidate exception/failure and keeps exiting `0`.
- `server.py` does not yet expose a canvas path (`server_canvas: absent`), and
  the candidate `layout`/`runtime`/`dock` stages are not executed offline.

These statuses are evidence, not harness errors: they will change as adjacent
modules land and the contract/renderer mismatch is fixed. Never treat a
candidate pass as a learning outcome; it only shows the fixture expectations
and offline checks were met.
