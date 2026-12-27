# Frozen Honeycomb short-answer evaluation

For [doe-training #10](https://github.com/nayeemrahman13/doe-training/pull/10#issuecomment-8114160628).
Evaluation only. Do not train on these prompts or reconstruct them. The public
branch contains the original `prompts.jsonl`, `adapter.py` and `bench.py`.
The sampler needs only the first two. Keep the private scoring bundle off
the sampling path: it contains gold answers and recorded Sol responses.

From the repository root, verify the frozen input before sampling:

```sh
cd experiments/understanding/trials/malone
python3 -c 'from adapter import prompts; print(len(prompts("prompts.jsonl")))'
```

Expect 60 rows and SHA-256 `77f9a1e3dbcb3d1ee399194e044df6b75a14754f202bc26ee252a3191c95aeea`
for the file. IDs 1-48 are prior questions, 49-60 new. Adjacent IDs form
30 pairs. With the existing Doe Fireworks sampler and cookbook helpers:

```python
adapter.replay(path, output, checkpoint, sampler, renderer, tokenizer,
               normalize_messages, FiretitanSamplingParams,
               parse_inkling_sensus_completion)
```

Use a new output file per configuration: base Inkling 2 Small thinking on
and off, then `ifrl-final`, `stage2-final`, `mopd-final` thinking off.
Keep the original ID and prompt digest. Record actual thinking behavior.
Use recorded GPT-6.2 Sol low as the sixth configuration, not a new call.

## Private scoring

The original `bench.py` depends on the sibling `economy` package and gold
files. It is included for provenance, **not standalone on this branch**.
Return the five JSONL files to the benchmark owner, or run from the root
of the separately shared private zip after sampling:

```sh
python3 -B -m experiments.understanding.trials.malone.bench \
  experiments/understanding/trials/malone/sol.jsonl /absolute/path/to/checkpoint.jsonl
```

Use unique filenames. Do not pass live flags. The Sol replay should have
58/60 exact fields, 28/30 pairs, and 12/12 new fields. Score explanations
separately from numeric answers. Keep these results separate from SENSUS.
