"""Matched short-teaching evaluation; only --live makes inference calls."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
from random import Random
from statistics import median

from ..economy.report import score
from ..economy.run import CASES, PROMPTS, request


HERE = Path(__file__).resolve().parent
ITEMS = CASES + json.loads((HERE.parent/"economy/validation.json").read_text()) + json.loads((HERE/"fresh.json").read_text())
MODELS = {"sol": ("openai/gpt-6.2-sol", 2, 10, "low", .30),
          "small": ("thinkingmachines/inkling-2-small", .16, .51, "none", .05),
          "mini": ("thinkingmachines/inkling-2-mini", .03, .11, "none", .05)}


def task(i):
    messages = [dict(role="system",content=PROMPTS["direct"]),dict(role="user",content=ITEMS[i][0])]
    digest = sha256(json.dumps(messages, sort_keys=True).encode()).hexdigest()
    return dict(id=i+1, messages=messages, prompt_sha256=digest)


def live(name):
    pinned = name in ("fireworks","disabled")
    model, pin, pout, effort, cap = MODELS["small" if pinned else name]
    if pinned:
        pin, pout = .30, 1
    key = json.loads((Path.home()/".config/stretch-search/config.json").read_text())["OPENROUTER_API_KEY"]
    order = list(range(len(ITEMS)))
    Random(671).shuffle(order)
    spent = 0
    with (HERE/f"{name}.jsonl").open("x") as log:
        for i in order:
            if spent + (1000*pin+3200*pout)/1e6 > cap:
                break
            job = task(i)
            payload = dict(model=model,messages=job.pop("messages"),stream=True,stream_options={"include_usage":True},
                           max_tokens=1600,reasoning=dict(effort=effort,exclude=True),
                           provider=dict(max_price=dict(prompt=pin,completion=pout),allow_fallbacks=False))
            if pinned:
                del payload["reasoning"]
                payload["provider"]["only"] = ["Fireworks"]
                if name=="disabled":
                    payload["reasoning"] = {"enabled": False}
            row = request(key,payload)
            print(json.dumps(dict(**job,**row)),file=log,flush=True)
            if not row.get("done") or row.get("cost") is None or row.get("model")!=model:
                print(name,"stopped",row.get("http"),row.get("error"),flush=True)
                break
            spent += row["cost"]
    print(name,spent,flush=True)


def evaluate(path):
    records = {}
    for line in path.read_text().splitlines():
        r = json.loads(line)
        i = r["id"]-1
        if not 0 <= i < len(ITEMS) or i in records or r["prompt_sha256"] != task(i)["prompt_sha256"]:
            raise ValueError("duplicate, unknown or mismatched prompt")
        records[i] = r
    checks = [score(records.get(i),item,"direct") for i,item in enumerate(ITEMS)]
    def aggregate(rows):
        return dict(correct=sum(c["correct"] for c in rows), assigned=len(rows),
                    pairs=sum(a["correct"] and b["correct"] for a,b in zip(rows[::2],rows[1::2])),
                    over30=sum(len(c.get("say","").split())>30 for c in rows))
    def values(k):
        return [r[k] for r in records.values() if r.get(k) is not None]
    costs = values("cost")
    return dict(all=aggregate(checks),fresh=aggregate(checks[48:]),attempts=len(records),
                first_ms=median(values("first_ms") or [None]),total_ms=median(values("ms") or [None]),
                reported_usd=round(sum(costs),9) if costs else None,checks=checks)


if __name__=="__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--fireworks", action="store_true")
    parser.add_argument("--disabled", action="store_true")
    parser.add_argument("--export", action="store_true")
    parser.add_argument("files",nargs="*",type=Path)
    args = parser.parse_args()
    if args.export:
        for i in range(len(ITEMS)):
            print(json.dumps(task(i)))
    elif args.disabled:
        live("disabled")
    elif args.fireworks:
        live("fireworks")
    elif args.live:
        with ThreadPoolExecutor(max_workers=3) as pool:
            list(pool.map(live,MODELS))
    else:
        print(json.dumps({str(p.name):evaluate(p) for p in args.files or
                          [HERE/f"{name}.jsonl" for name in (*MODELS,"fireworks","disabled")]},indent=2,ensure_ascii=False))
