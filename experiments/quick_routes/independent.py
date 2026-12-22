"""Re-score the two saved, shuffled classifier runs and two deterministic rules."""
import json
from pathlib import Path
import evaluate


def main():
    here = Path(__file__).parent
    cases = json.loads((here / "independent.json").read_text())
    picks = json.loads((here / "blind_picks.json").read_text())
    assert len(cases) == len(picks) == len({row["id"] for row in cases})
    rows = []
    for case in cases:
        ctx = evaluate.build_ctx(dict(question=case["question"], blocks=[case["text"]]))
        votes = (evaluate.lp.choose_representation(ctx)["kind"],
                 evaluate.candidate_choose(ctx)["kind"], *picks[case["id"]])
        rows.append((case["id"], [view in case["allowed"] for view in votes]))
    print("Passes against allowed labels. Columns are baseline, candidate, blind A, blind B")
    for group in ["all", "a", "b", "c", "d"]:
        subset = [hits for key, hits in rows if group == "all" or key.endswith("-" + group)]
        print(group, len(subset), *[sum(col) for col in zip(*subset)])
    print("identical blind choices", sum(a == b for a, b in picks.values()), "/", len(picks))


if __name__ == "__main__":
    main()
