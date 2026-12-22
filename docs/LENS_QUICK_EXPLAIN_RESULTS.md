# Quick Explain architecture trials

**21 December 2026 · Honeycomb Lens**

[Open the screenshot review](../render-review/quick-explain/index.html) · [Native measurements](../render-review/quick-explain/native.json) · [Original plan](LENS_QUICK_EXPLAIN.md)

## Decision

Keep the existing SVG engine. Let a single writer answer the reader and specify the relationship to draw. Have local code own the geometry, math and interactive state. The model should be able to choose a sentence alone, ask for missing context, or give a small visual description. Keep the full lesson available for a follow-up.

The strongest finding was a mismatch between a correct answer and what appeared on screen. A partition declared eight items across two groups. The renderer selected the first option, one group. A membrane diagram had the reverse problem. The slider changed the readout while the drawing stayed fixed. Both records had passed schema validation. A screenshot and an independent calculation of the expected state caught the problems.

Keep the feature opt-in. The current flag gives us a native test surface for the smaller card and one-beat planner. The alternative compact writer still needs a held-out test in the application.

## What runs where

| Surface | Scope |
| --- | --- |
| Honeycomb with `./launch_lens.sh --quick-explain` | The launcher enables v2. Server health and an explicit request flag negotiate Quick Explain for fresh Circle selections. The existing client gets a 350-token ceiling for routine cases or 600 for geometry. It requests one complete v2 beat, validates before exposing it, checks for misleading controls and blocks image work. Follow-ups return to full v2. Use `--offline-canvas` as well for local fallback only. |
| Existing lessons | The new mode is off by default. Shared fixes include honoring the authored initial grouping, improving group labels, committing the validated follow-up context after successful emission and improving visibility measurement. Full mode keeps its existing generation prompt. |
| [Routing experiment](../experiments/quick_routes/RESULTS.md) | Two deterministic strategies and two saved model runs. The experimental keyword rules are excluded from production. |
| [Compact writer](../experiments/quick_brief/prompt.txt) and [compiler](../experiments/quick_brief/compiler.py) | Research only. Ten forms compile to the current v2 contract. Explicit [wave parameters](../lesson_wave.py) and [volcano landmarks](../lesson_cutaway.py) let local code build detailed pictures. These examples are not injected into live student responses. |

## What we measured

### View choice

The proposed keyword router matched 58 of 60 labels in the exercise authored by its designer. In a separate set of 48 cases, the router and the existing chooser each matched 16. Two fresh Nexus sessions each matched 41 of the 48 labels and agreed with one another on 38. They received shuffled inputs and the available view names, without the reference answers. One other agent wrote the labels. The measured outcome was selection of an acceptable view. Both the questions and reference labels were synthetic.

**Implication.** Give the author enough freedom to choose its own view while writing. Use a narrow rule when the relationship is actually parsed, as in an exact grouping. A keyword like “wave” or “train” provides much weaker evidence. A second model call for routing has no demonstrated benefit here.

### One-pass authoring

Each path received [20 synthetic selections](../experiments/quick_brief/passages.json) twice. These included cooling tea, chord progressions, language change, geography, a crawler, a ferry, historical evidence, albedo, electricity, transit, waves, volcanology and shared attention heads. Sixteen were drawn from the separate routing set and four were targeted cases. This sample is a diagnostic exercise. The direct path selected a text prompt on 18 of 20 examples and a sequence on two. This is an intentionally hard sample for the narrow prompt. It does not represent the traffic mix.

| Outcome | Direct v2 beat | Compact description |
| --- | ---: | ---: |
| Mean compact JSON output characters | 388.675 | 186.6 |
| Responses containing a non-text mark after validation | 4/40 | 28/40 |
| Fallback to a source excerpt | 6/40 | 0/40 |
| Same first element type across runs | 18/20 | 14/20 |
| Full semantic score from one blinded AI reviewer | 29/40 | 31/40 |

Two separate Nexus Auto sessions per format wrote batches of 20 outputs without seeing scores. All four sessions reported DeepSeek V4.1 Flash 1214 Ultrafast. Another session on that same model reviewed shuffled, anonymous sentences and diagram content. The rubric assigned 0 for misleading or irrelevant, 1 for incomplete and 2 for correct and sufficient. It allowed a useful definition or necessary clarification to score 2. No answer received a zero. [Frozen judgments](../experiments/quick_brief/assessment.json) include the text shown to the reviewer before later fixes. The reviewer saw semantic descriptions of compact visuals and the validated content of direct records. It could infer the approach from those different structures and could not grade layout.

The compact records were about 52% shorter. Character counts exclude input, model reasoning, API framing and local expansion. These runs do not establish billed cost, live response times or student comprehension. A two-answer gap from one model judge offers little evidence of improved accuracy. The larger number of drawings matters only when the picture answers the question.

### Native verification

The [macOS probe](../tests/canvas/native/quick_probe.py) uses a hidden WKWebView, Honeycomb’s production overlay and loopback server, a synthetic lasso and deterministic replacements for OCR, the bridge and model. It uses the four [saved showcase responses](../render-review/v2-showcase/index.html). It verifies negotiation, paint, protected source bounds for quick cards, local interaction, dismissal and interruption. It makes no live inference or desktop capture. The test uses one initial request and a separate intentionally interrupted request per case.

- **8/8 passed at 1440 × 900.** Each quick case opened directly. All four full lessons needed an explicit Open lesson click. The earlier 1440 × 1200 smoke test had hidden this difference.
- The quick osmosis control passed 10 → 2 → 0 → 10 with two solute marks on the left. The net cue moved right → balanced → left → right. Mark counts, labels and readouts matched. The request count stayed at one across all four states.
- The four synthetic quick cases took 38–90 ms from simulated region readiness to observation of a final card in the DOM. This includes polling and excludes real capture, OCR and inference. The later snapshot waits for settling. The absolute times have no end-to-end product interpretation.
- A quick card can retry at 320 pixels with the same obstacle solver before collapsing to a pin. When a margin is genuinely full the pin remains available. Test fixtures cover a particular geometry and do not prove every document layout will fit.

## Iris review notes

These are applications of the [Iris guides in the plan](LENS_QUICK_EXPLAIN.md#where-iris-belongs). No skill bundle or extra inference is loaded on selection.

| Reader task | What the image could imply | Change and verification |
| --- | --- | --- |
| Predict the direction of water movement | A frozen count and a number labeled flow suggest a real rate | Selective membrane checks, one shared state, neutral labels, square solute and round water. The native reversal test checks the visible result. |
| Find the conduit | Four clustered pins compete with the passage | In the local prototype, shared landmarks tie the highlight to the channel. Compare [saved](../render-review/quick-explain/quick_volcano.png) and [prototype](../render-review/quick-explain/conduit.png) cards. |
| Explain why an opposing pair becomes flat | A flat line alone could mean both inputs vanished | Draw both waves and their sum on equal scales. A phase in turns stays independent of chart width and cycle count. Tests cover six cycle counts and unequal amplitudes. [Equal](../render-review/quick-explain/cancellation.png) and [unequal](../render-review/quick-explain/partial.png) examples use one control. |
| Count how many queries use one KV head | Grid wrapping ran wires through labels and the wrong group opened | A narrow [two-row grouping](../render-review/quick-explain/grouping.png) retains the order of choices and starts at two. Tests verify counts, wires and arithmetic through changes. |
| Identify who heard an aside | The two saved panels label the same speaker and supplied invented quotations | Quick mode removes quotes absent from cited blocks. The [remaining panels](../render-review/quick-explain/quick_globe.png) still rely on the caption to identify the listeners. Improve the role labels before rollout. |

## Release gate

Run the direct and compact writers on fresh student-like selections, one request per example. Require correct branch coverage in route diagrams, consistent units and time windows in comparisons, and honest missing-context answers. If essential information exceeds the representation, fall back to a shorter truthful statement. A capped link list must never silently turn a branch into a straight line. Check 320 and 448 pixels on light, dark and busy pages, reduced motion, keyboard, and simulated color-vision differences.

Then counterbalance the two approaches with readers. Ask for a prediction before they move the control, what surprised them, and what the next sentence means once they resume. Separate younger readers’ interest from college readers’ ability to transfer the concept. Record timing, misconception count, and billed cost per correct answer. There has been no student study or paid production benchmark.

## Reproduce locally

Run from the repository root. The Node suite uses installed Playwright WebKit when available. Set `HONEYCOMB_QUICK_PLAYWRIGHT` to the local Playwright module path if needed. The native probe requires macOS, Swift and WebKit. Its report and raw captures default to a temporary directory.

```sh
python3 experiments/quick_routes/evaluate.py --split all
python3 experiments/quick_routes/independent.py
python3 experiments/quick_brief/compare.py --fixtures /tmp/honeycomb-brief-replay
python3 -m unittest discover -q
python3 -m unittest -q experiments.quick_brief.test_compiler
python3 -m unittest discover -s tests/canvas/replay -q
node --test tests/canvas/*.test.mjs
python3 tests/canvas/native/quick_probe.py
```

The recorded run passed 632 tests in default Python discovery, 36 compact-compiler tests, 32 replay checks and 279 Node tests. The original workspace already had uncommitted work. No deployment or change of default model was made.
