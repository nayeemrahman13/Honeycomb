"""Replay two pairs of frozen, one-pass authoring trials. No network access.

Run python3 experiments/quick_brief/compare.py [--fixtures /tmp/quick-fixtures]
to measure output size and contract acceptance, or to load fixtures into replay.
Length is counted in Unicode characters of compact JSON, not billed tokens.
"""
import argparse
import json
from pathlib import Path
import statistics
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from experiments.quick_brief.compiler import compile_brief, synthetic_ctx
import lesson_contract as contract
import lesson_planner as planner


def compact(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


class SavedOutput:
    def __init__(self, data):
        self.json = compact(data)

    def stream_json(self, messages, on_delta):
        on_delta(self.json)
        return self.json


def replay(run, passage, record):
    ctx = synthetic_ctx(passage["passage"], passage["question"])
    ctx["flags"]["quick_explain"] = True
    usage = {}
    if run.startswith("brief"):
        lesson = compile_brief(record, ctx)
    else:
        lesson = planner.stream_lesson(SavedOutput(record), ctx, usage=usage)
    checked = contract.validate_lesson(lesson, source_ids=["s1"], verified_crop=True)
    assert checked["ok"] and checked["complete"], checked["errors"]
    beat, = checked["lesson"]["beats"]
    kinds = [e["t"] for e in beat.get("elements", [])]
    drawn = bool(set(kinds).difference(("note", "text")))
    return dict(input=checked["lesson"], sources=ctx["blocks"], source_ids=["s1"],
                verified_crop=True), dict(size=len(compact(record)), drawing=drawn,
                                         fallback=bool(usage.get("quick_fallback")),
                                         form=kinds[0] if kinds else "none")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fixtures", type=Path)
    args = ap.parse_args()
    if args.fixtures:
        args.fixtures.mkdir(parents=True, exist_ok=True)
    passages = json.loads((HERE / "passages.json").read_text())
    assessments = json.loads((HERE / "assessment.json").read_text())
    for family in ("direct", "brief"):
        both = []
        for run in (family + "-a", family + "-b"):
            records = json.loads((HERE / (run + ".json")).read_text())
            assert len(records) == len(passages)
            measures = []
            for i, (p, record) in enumerate(zip(passages, records)):
                assert p["n"] == i
                fixture, score = replay(run, p, record)
                measures.append(score)
                if args.fixtures:
                    (args.fixtures / ("%s-%02d.json" % (run, i))).write_text(compact(fixture))
            print(run, "n", len(measures), "drawings", sum(m["drawing"] for m in measures),
                  "fallback", [i for i, m in enumerate(measures) if m["fallback"]],
                  "mean chars", statistics.mean(m["size"] for m in measures))
            both.append(measures)
        print("Matching first element types", sum(a["form"] == b["form"] for a,b in zip(*both)))
        print("Mean chars", statistics.mean(m["size"] for run in both for m in run))
        grades = [g["score"] for name, g in assessments.items() if name.startswith(family + "-")]
        assert len(grades) == 2 * len(passages)
        print("Frozen reviewer scores (0, 1, 2)", *(grades.count(s) for s in range(3)))


if __name__ == "__main__":
    main()
