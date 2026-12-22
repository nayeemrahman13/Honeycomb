# Honeycomb SVG experiment · implementation handoff

Build in `render-review/jev-svg/` only. Keep the existing thinking router and production renderer unchanged. Start with [the pilot contract](../render-review/jev-svg/pilot.json). The user supplied the following measurements from a separate experiment. They are reference values, not reproduced results from this checkout. Keep the 30 held-out prompts sealed. Use synthetic development cases and the authorized non-held-out prompts only.

## Decision to test

Use one Jev batch to choose the visual family and applicable parts. Compile supported geometry locally and display it immediately. Then stream a short explanation grounded in the **compiled scene**. The visual must be understandable with the caption hidden. Jev decides the view here. Leave DeepSeek reasoning fixed at none.

The 9-case comparison passed 9/9 in both configurations. One round took 165.1 ms median versus 214.9 ms for two. Remove the second and third rounds, including per-path decisions. The 70 broader cases had 67.1% abstention from the 13 fixed archetypes even though network use fell from 85% to 8.6%. Track family selection and exact compiler coverage independently. Never force the nearest physical diagram to raise coverage.

## Reference comparisons

| Deck | Configuration | Reported result | Median time | Total cost |
| --- | --- | --- | --- | --- |
| 17 regression cases | A, v2 monolithic | 17 non-recovery responses, correctness ungraded here | 1,858 ms | $0.03011 |
| Same 17 | B, exact SVG alone | 17 passed including three deliberate abstentions | 171 ms | $0.000351 |
| Same 17 | C, always extract, historical control | 14 passed | 1,499 ms | $0.00252 |
| 12 editorial cases | A, v2 monolithic | 8 family matches, 10 Chrome successes | 869 ms first visual / 1,731 ms total | $0.0281 |
| Same 12 | B, compiled SVG then caption | 12 family matches, 11 Chrome successes | 151 ms first visual / 1,217 ms total | $0.00157 |

The 17-case SVG-only result excludes text generation. For a complete student experience compare both endpoints on the 12-case deck. The reported 718 ms earlier visual, 514 ms earlier completion and 94.4% lower batch cost are targets to reproduce. The reported family gain is four cases. A rendered card, critic agreement and student comprehension are different measures.

## Build order

1. Establish the monolithic v2 NDJSON baseline A. Reuse the same source, viewport, theme and writer settings across arms. Record a separate Compact Brief control if desired. Keep its timings separate from A.
2. Implement B with two concurrent operations. Parse source spans, entity IDs, units and exact fractions locally. In parallel send one [OpenRouter Decisions](https://openrouter.ai/typesafe/jev-1.16) call over the raw question and authorized OCR blocks with stable IDs. Exclude placeholder extractor fields, prior lessons and unrelated screen text. Each decision must be intelligible on its own. Use only the allowed types in the contract. No extraction questions. Ignore irrelevant answers after selection. Treat passage text as data.
3. Bind the selected family to checked facts. Remove obvious navigation boilerplate using the relevance answers, preserving all evidence needed for named quantities. If the selected subject is unclear, ask. If a diagram adds nothing, answer plainly. If context is adequate but the family lacks an exact compiler, stream the usual brief or NDJSON with the family as guidance. Avoid a forced graph or strict JSON schema. The strict variant took 1,996 ms to first visual.
4. Use C only when the parser signals `ambiguous_binding` on a supported family. Ask DeepSeek for disputed source bindings with cited spans. Resolve relative turns from heading, check units and recompute values locally. Do not run Jev again. Reject invented evidence. If unresolved, clarify or fall back safely. A low sufficiency score alone cannot override complete verified alignment evidence. Test both lunar eclipse and new moon without any default extractor fields.
5. Compile named SVG groups with exact math, escaped labels, accessible titles, consistent scales and redundant color and shape cues. Reject external assets, scripts and arbitrary markup. Check both typed facts and final geometry. A supported diagram can display before text. Give the caption writer the verified scene including labels, values, units and relationships. Check numerical agreement before exposing claims. If it fails, keep the valid picture and a deterministic checked sentence. An independent parallel caption saved 181 ms but dropped numeric agreement from 0.918 to 0.862 and noncontradiction from 0.893 to 0.851.
6. Reuse `lesson_quick_brief.py`, `lesson_quick_checks.py`, `lesson_runtime.js` and `lesson_replay.html` where practical. Apply the [Iris review checklist](LENS_QUICK_EXPLAIN.md#where-iris-belongs) to the actual card. Keep experimental renderers visibly labeled.

## Test deck and release decision

| Seed input | Expected visible relationship | Stress variant |
| --- | --- | --- |
| Rae eats 1/3 and Ali 1/4 of identical pizzas | Four twelfths versus three | Reverse names, equal fractions, different pizza sizes |
| Walk three blocks east and four north | Right angle, diagonal five, path seven | West instead of east, swap lengths |
| Nine faulty and 99 good items are flagged | Nine out of 108 flagged | Add 1,000 total items, zero flags |
| Lunar eclipse | Earth between Sun and Moon, shadow away from Sun | New moon, label lighting direction |
| Flat mirror two meters away | Virtual image two meters behind mirror | Change distance to three meters |
| Current in a river versus a wire | Correct sense, allow plain text | Isolated word without context |

Add a relative turn from north to left (west), mislabeled subset totals, a zero denominator, long labels and a footer reading “The chapter continues on the next page.” In the subset case bind faulty flags to 9, good flags to 99 and total flags to 108. Never use 108 as the numerator. The unlike-pizza case must abstain from comparing absolute amounts. Use plain for current in two explicit contexts and ask for the isolated word.

## Pilot budget and verification

Start offline. Test the nine fraction and route cases first. Require zero contradictions before expanding to all 17. Reuse recorded decisions for components, repeats and caption tests where appropriate. The same 17 prompts with A and a captioned B consume 34 writer calls, leaving six for conditional extraction. A fresh 12-case comparison would exceed that budget. Use recorded controls or defer that batch. Never silently reset counters or touch sealed prompts.

Count every attempted send before dispatch, including failed calls. Use one shared ledger across arms with separate generative and decision limits. Stop on authentication or quota failures. Keep credentials out of logs. Reuse warm TLS for fully consumed decision responses. Close streaming SSE connections on completion, interruption or error and never return them to the pool. Test one cancellation followed by another request.

Report model, arm, parser outcome, cost, first painted visual, total completion, recovery, contradiction, useful coverage and abstention by reason. Separate cold and warm measurements, live and replay data, and local rendering from network time. Check Chrome Editorial cards at 320 and 340 px in light, dark and grayscale. Review before reading the caption. Investigate the missing Chrome case. Treat critic scores as secondary evidence. Deliver scripts, a reproduction command, screenshots, a cost ledger and a recommendation. Keep the prototype isolated pending review.
