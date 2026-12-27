"""Evaluation-only bridge for an already loaded Doe Fireworks sampler.

Use from the cookbook environment with the renderer, tokenizer and helpers
used by doe-training's training/fireworks_sensus.py. No session creation,
checkpoint mutation, training, or deletion. Keep the prompts out of SFT/RL.
"""
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter


def prompts(path):
    jobs = [json.loads(line) for line in Path(path).read_text().splitlines()]
    if len(jobs) != 60 or sorted(j["id"] for j in jobs) != list(range(1,61)):
        raise ValueError("Expected 60 unique evaluation items")
    for job in jobs:
        content = json.dumps(job["messages"], sort_keys=True).encode()
        if sha256(content).hexdigest() != job["prompt_sha256"]:
            raise ValueError("Prompt changed")
    return jobs


def replay(path, output, checkpoint, sampler, renderer, tokenizer, normalize_messages,
           sampling_params, parse_completion):
    jobs = prompts(path)
    stops = renderer.get_stop_sequences()
    ids = {s for s in stops if isinstance(s, int)}
    params = sampling_params(max_tokens=1600, temperature=0, top_p=1.0, stop=stops)
    with Path(output).open("x") as log:
        for job in jobs:
            prompt = renderer.build_generation_prompt(normalize_messages(job["messages"]))
            if prompt.length + 1600 > 8192:
                raise ValueError("Prompt exceeds context budget")
            start = perf_counter()
            result = sampler.sample(prompt=prompt, num_samples=1, sampling_params=params).result(timeout=180)
            elapsed = perf_counter()-start
            seq = result.sequences[0]
            tokens = list(seq.tokens)
            parsed = parse_completion(tokenizer.decode(tokens, skip_special_tokens=False),
                                      tokens=tokens, stop_reason=seq.stop_reason, stop_ids=ids,
                                      max_tokens=1600, prompt_tokens=prompt.length,
                                      latency_seconds=elapsed)
            row = dict(id=job["id"], prompt_sha256=job["prompt_sha256"], model=checkpoint,
                       text=parsed["text"], finish=parsed["finish_reason"], done=True,
                       ms=round(1000*elapsed), completion_tokens=len(tokens),
                       thinking_frame=parsed["thinking_frame"])
            print(json.dumps(row),file=log,flush=True)
