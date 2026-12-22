# Quick routes challenge

**Decision after the independent check**  Keep the experimental keyword rules out of Honeycomb. The author of the rules also designed the first 60 examples. Another agent subsequently wrote [48 cases](independent.json) without the first set or its results. Both deterministic choosers matched the allowed labels on **16 of 48**. The candidate's 58 of 60 in the original exercise did not generalize.

Two fresh Nexus Auto sessions received the same shuffled passages and candidate view names with no expected answers. Their [saved choices](blind_picks.json) each matched 41 of 48 allowed labels. They chose exactly the same view on 38 cases. Both sessions ran DeepSeek V4.1 Flash 1214 Ultrafast. The labels are synthetic judgments from one agent. These are view choices, with no measurement of diagram quality, explanation accuracy, or students.

Run `python3 experiments/quick_routes/independent.py` from the repository root. The four suffixes represent an initial selection, a variation, a question, and a counterexample. As in the original challenge, text-only answers can be correct. The stronger result motivates letting the writer choose the view during its one response. Adding a routing inference would consume the latency this design aims to save.

## Original rule-writing exercise

**The following section concerns the original 60 cases only.** No model was called, no lesson was generated or rendered, and no live/student data is involved. "Agreement" means the chooser's representation hint matched a pre-registered acceptable outcome; it does not measure lesson correctness. Labels, split and metrics were pre-registered in [challenge.json](challenge.json) before the candidate rules were written. Candidate rules live only in [evaluate.py](evaluate.py); no production or test files were edited.

Reproduce (from repo root, Python 3.14.6, no network):

```
python3 experiments/quick_routes/evaluate.py --split dev
python3 experiments/quick_routes/evaluate.py --split blind
python3 experiments/quick_routes/evaluate.py --split all
```

Baseline: `lesson_planner.choose_representation(ctx)` at `lesson_planner.py` sha256[:16] `7d6ee12603cbb2f9` (shared checkout; re-run records the current hash).

## Design

- 60 examples, 15 groups × 4 variants (`paraphrase`, `notation`, `misleading`, `question_change`); 8 dev groups (32 examples) and 7 blind groups (28 examples), split fixed in `challenge.json` before rules existed.
- Domains: science (osmosis, kinetic energy, lever, wave, prism), art (volcano cutaway), CS (network, partition, binary search), social science (demand, inflation), literature (two aside/differing-knowledge cases), unknowns (invented subject), visual-only (crop-only, user ink).
- Candidate: uses signals the baseline ignores (typed question, ink/crop flags, link/arrow relations instead of `len(blocks) >= 2`, co-variation, two-sided balance, sum/cancel, numeral words, guarded topic cues) and returns explicit `abstain` (do not force a representation-specific grammar) instead of arbitrary `text`/`network`. No new topic templates; structured parsers are reused from `lesson_planner`.
- Dev was run first (32/32, no rule changes needed); blind was then run once with rules frozen. Rules were not changed after blind.

## Results (denominators shown)

| Split | Examples | Groups | Baseline hint agreement | Candidate hint agreement | Baseline group consistency | Candidate group consistency |
| --- | --- | --- | --- | --- | --- | --- |
| dev | 32 | 8 | 10/32 (31.2%) | 32/32 (100.0%) | 0/8 | 8/8 |
| blind | 28 | 7 | 13/28 (46.4%) | 26/28 (92.9%) | 0/7 | 6/7 |
| all | 60 | 15 | 23/60 (38.3%) | 58/60 (96.7%) | 0/15 | 14/15 |

Per variant (agreement, all 60): paraphrase baseline 6/15 vs candidate 14/15; notation 10/15 vs 14/15; misleading 4/15 vs 15/15; question_change 3/15 vs 15/15. Dev/blind split: paraphrase 2/8→8/8, 4/7→6/7; notation 5/8→8/8, 5/7→6/7; misleading 2/8→8/8, 2/7→7/7; question_change 1/8→8/8, 2/7→7/7.

Fallback / abstention:

| Metric | Dev (32) | Blind (28) | All (60) |
| --- | --- | --- | --- |
| Baseline abstains | 0 | 0 | 0 |
| Baseline default-`text` failures (`text` not acceptable) | 6 | 5 | 11 |
| Baseline arbitrary-`network` failures | 8 | 0 | 8 |
| Candidate abstains | 8 | 7 | 15 |
| — appropriate (`abstain` in acceptable) | 8 | 5 | 13 |
| — over-abstain (failure) | 0 | 2 | 2 |

## Failures, reported separately

**Dev — baseline failures (22/32):** `g01_misleading`, `g01_question_change`, `g02_paraphrase`, `g02_notation`, `g02_misleading`, `g02_question_change`, `g03_paraphrase`, `g03_misleading`, `g03_question_change`, `g04_paraphrase`, `g05_notation`, `g05_misleading`, `g05_question_change`, `g06_paraphrase`, `g06_question_change`, `g07_paraphrase`, `g07_misleading`, `g07_question_change`, `g08_paraphrase`, `g08_notation`, `g08_misleading`, `g08_question_change`. Candidate failures: none.

**Blind — baseline failures (15/28):** `g09_paraphrase`, `g09_notation`, `g10_paraphrase`, `g10_misleading`, `g10_question_change`, `g11_paraphrase`, `g11_notation`, `g12_misleading`, `g12_question_change`, `g13_misleading`, `g13_question_change`, `g14_misleading`, `g14_question_change`, `g15_misleading`, `g15_question_change`.

**Blind — candidate failures (2/28):**
- `g11_paraphrase`: "Printing money faster than output grows pushes prices up." → candidate `abstain`; acceptable `plot`. Co-variation rule required both an up and a down term; "up" alone was not in the up-term list.
- `g11_notation`: "money supply M grows 10%, real output grows 3%, prices rise about 7%" → candidate `abstain`; acceptable `plot`. Only rising terms; rule required opposing directions.

**Counterexamples:** baseline passes where candidate fails: 0/60. Both fail: the two inflation examples above. Baseline passes that are accidental: `g03_notation` returned `equation` by parsing the truncated `d1 = 0` (from `d1 = 0.5`) and `g04_notation` returned `equation` for `Q = 80` rather than `Q = 100 - 2P`. Both counted as agreement because `equation` was acceptable, which illustrates that hint agreement is not lesson correctness.

## Architectural insights

1. **The hint selects the prompt grammar.** `quick_system_prompt(kind)` picks one `_QUICK_GRAMMARS[kind]`; a wrong hint constrains the model to the wrong representation (e.g. baseline sends wave and economics to the `text` grammar, two-block kinetic energy to `network`, figurative osmosis to `particles`). Routing errors are therefore not neutral, and a safer `abstain` (defer to the broad planner or let the model choose) avoids forcing the wrong grammar.
2. **The typed question is the highest-yield missing signal.** When OCR blocks exist, baseline never reads `ctx["question"]`. Definition questions over a relationship source were baseline 3/15; a single definition-question rule made candidate 15/15. Source vs question must be explicit in the hint.
3. **Ink and crop-only are invisible to the baseline.** Crop-only with a blank question returns `text` ("no source text to draw") while a crop image is attached; ink over printed text still routes on the printed text. Candidate abstains unless the typed question itself is self-contained notation. Baseline failed 3/4 ink/crop dev cases.
4. **`len(blocks) >= 2 → network` is arbitrary.** It caused all 8 baseline arbitrary-network failures (two-block definitions, unrelated facts, unknown subject, figurative energy). Genuine links need link/arrow relations; conversely `A -> B -> C` was sent to `text` because arrow notation was not read.
5. **Topic keyword cues fail in both directions:** 11/15 misleading variants failed baseline (figurative osmosis, seesaw, privately, aside, volcano, prism, discarded/halved, 2 departments share 1 budget), and paraphrases that drop cue words failed (pivot balance, demand co-variation, reader-knows contrast, wave cancellation, word numerals). Guarding cues with co-occurrence/digits/process verbs plus structural relation cues fixed all 15 misleading variants and 14/15 paraphrases, but the candidate is now larger than "tiny" and still missed unidirectional quantitative change (`g11`), where it abstained rather than misrouting.
6. **Abstain is safer, not a success.** On the two inflation cases, candidate abstained on a clear relationship where `plot` was warranted; the baseline's `text` was also wrong. An abstain needs a real fallback path that can still pick a representation from the broad planner; otherwise clear cases lose the useful representation-specific prompt.
