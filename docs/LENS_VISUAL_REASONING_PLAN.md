# Honeycomb visual reasoning plan

A student circles a confusing phrase, sees the relationship that resolves it, and returns to the page. The strongest test is whether the picture alone leads to the same answer as the caption.

## Adaptive thinking experiment

Run `bash launch_lens.sh --modal --adaptive-thinking` with the existing Modal configuration. This implies Quick Brief and Canvas v2. Omit the adaptive flag and use `--quick-brief` for the control. The launcher checks server capabilities before reusing a port. Use a separate port for an existing session running different settings.

The server selects one budget before the existing request. The English heuristic looks at the question first, then the bounded selection if there is no question. Explicit derivations, proofs and conditional probability questions get low effort and up to 1,500 completion tokens including reasoning. Other brief requests keep none and 350. Image-only questions without readable cues stay fast. No extra model call, screen access or retry. This experiment is off by default.

Run `PYTHONPATH=. python3 render-review/adaptive/bench.py` from the repository root to replace the final results with 16 live Modal calls. The sample uses synthetic authorized OCR blocks and alternates control order. Times cover client selection through validated completion, excluding capture, OCR and display. See [initial broad experiment](../render-review/adaptive/broad.json) and [narrow rerun](../render-review/adaptive/results.json). The broad experiment also escalated fractions, distance and causation. Two of eight adaptive calls fell back, including a 12.39 s fraction call at the token ceiling. The narrowed run escalated two of eight and had no fallback. The calculus answer exposed the missing 6 + h step. The probability answer gave a percentage. Both controls were mathematically sound. Total completion tokens increased from 491 to 992 in the narrow pair of batches. A single run cannot establish a quality or latency win.

## 1. Make contradictions testable first

Start with failing fixtures in `test_lesson_quick_brief.py` and replay them through `lesson_replay.html`. Keep the original question, authorized synthetic selection, proposed brief and expected relationship together. Derive the expected answer independently of the renderer. Use the [Iris review practices](LENS_QUICK_EXPLAIN.md#where-iris-belongs) for evidence checks, alternative compositions, accessibility and stress tests.

| Fixture | What a reader should see | Mutation that must fail |
| --- | --- | --- |
| Third vs quarter of identical pizzas | Four of twelve vs three of twelve | Equal widths, inverted order or a grouping widget losing Ali |
| Three east then four north | Two perpendicular legs and a diagonal of five | Collinear nodes or a direct distance of seven |
| Nine faulty and 99 good flags | Nine of 108 flagged items, about 8.3% | Denominator of 1,000 or 10 |
| Higher taxes and prices before a revolt | Both preceded the revolt, cause unknown | Causal arrows or an assertion that both caused it |
| Mirror two meters away | Equal offsets across the mirror, four meters total | Image drawn on the viewer's side |

Swap labels, reverse order, change one quantity, remove an assumption and include unrelated numbers. Missing evidence should lead to an explicit qualification or a short question. Include equal values as a valid control.

## 2. Give the compiler facts it can check

Extend the compact record in `lesson_quick_brief.py` one form at a time. Preserve existing records and reuse the current stage, labels, lines and equation elements. Keep coordinates out of model output. First implement a fraction comparison with two labeled numerator/denominator pairs and an explicit common whole. Check positive denominators and matching units. Compute ordering by cross multiplication and derive both geometry and the numerical clause from the same values. Use equal-width strips with exact partitions, switching to proportional fills when marks become too dense. Avoid decimal labels for elementary comparisons.

Next add a perpendicular displacement form with signed distances and units. Compute endpoints and hypotenuse locally, preserve equal axis scale, mark the right angle and distinguish path from displacement with a dashed line. Then add a conditional count form with named population, eligible subset and successes. Check subset bounds and handle zero denominators explicitly. Follow with mirror, illumination and eclipse diagrams using shared positions and ray directions.

## 3. Check before display

In `compile_brief_or_downgrade`, validate the chosen form against the requested relationship, including legacy bars, split and link records. A generic graph cannot demonstrate angles. Reject equal bars for unequal comparable fractions. Build the caption from verified facts where possible. If only the picture fails, keep a checked sentence. If the conclusion is unsupported, ask for the missing assumption or state what is known. Never repeat a conflicting caption as a recovery. Record categorical reasons and timing without saving private text or images.

## 4. Decide whether to ship

For each new form run deterministic fixture tests, then inspect 320 and 340 px WebKit captures in light, dark and grayscale. Hide the caption first. Ask a reviewer which amount is larger, which path is shorter or which group is the denominator. Check label overlap, contrast and reduced motion. Capture a native selection-to-paint trace separately.

Proposed release gates for each form are zero contradictions on the mutation suite, at least 90% of supported prompts producing a useful diagram across ten variations with five live repeats each, and no regression in fast-path fallback rate. Count text-only recoveries separately so suppressing every picture cannot pass. Before enabling adaptive thinking by default, compare blind ratings on held-out questions, p50/p95 time, token usage and fallback rate by route. Target p95 under two seconds for fast answers and four for deliberate ones. Revisit the trigger when extra time fails to buy a clearer explanation. Test with students before claiming improved comprehension.

## Optional Jev effort selector

With OPENROUTER_API_KEY in the launch environment or the project .env (environment takes precedence), run `bash launch_lens.sh --modal --jev-thinking`. This enables local-first routing for Quick Brief. Simple definition requests stay at none. Explicit proofs and derivations get low effort. Ambiguous or unfamiliar tasks with verified selected text can make one OpenRouter Decisions call. It sends the bounded question and selected OCR text to TypeSafe Jev 1.16 via OpenRouter. It excludes images, surrounding screen blocks and prior lessons. The writer remains on Modal. Use `--adaptive-thinking` alone for local routing.

Scores at or below 0.30 select none and at or above 0.70 select low. In between, on malformed responses, network failures, worker saturation or after a 500 ms wait, use local rules. These are trial thresholds. The deadline limits waiting, and an already sent request may still finish and incur charges. Keep the global provider attempt ceiling in mind since a successful decision consumes one attempt before the writer.

For synthetic live checks run `PYTHONPATH=. python3 render-review/adaptive/jev_bench.py` and `PYTHONPATH=. python3 render-review/adaptive/jev_routes.py` with the key in the environment. The first measures eight API responses. For a paired answer comparison run `PYTHONPATH=. python3 render-review/adaptive/paired_hybrid.py` (12 live Modal calls plus Jev for uncertain prompts). The second routing script exercises six client selections without invoking the writer and writes jev_routes_hybrid.json. Neither measures student learning or end-to-end explanation time. The [separate SVG experiment](JEV_SVG_EXPERIMENT.md) has its own evaluation plan.


### Measuring the hybrid

Check `/api/health` for `jev_local_first` and the process-local `thinking_routes` counters. Keys combine the decision source (local, jev, fallback) with the effort (none, low). They count selections of an effort, including requests whose writer subsequently fails. They contain no text, IDs or keys and reset on restart. The fallback counter includes abstentions and transport failures. It cannot establish whether the final explanation helped a student.

Run `PYTHONPATH=. python3 render-review/adaptive/hybrid_replay.py` to reuse the saved decisions from the earlier OpenRouter trial. The replay checks that these examples keep the same effort with at most one decision call and estimates avoided wait using the earlier samples. It does not contact Jev or the writer.
