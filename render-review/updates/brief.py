"""Generate an offline Honeycomb summary from a change and comparable measurements.

python3 render-review/updates/brief.py update "Revised the SVG pilot plan"
Add --pair 214.9 165.1 --metric "median latency" --unit ms --source supplied
"""
import argparse
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import lesson_planner
import lesson_quick_brief


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    parser.add_argument("change")
    parser.add_argument("--pair", nargs=2, type=Decimal, metavar=("BEFORE", "AFTER"))
    parser.add_argument("--metric")
    parser.add_argument("--unit")
    parser.add_argument("--source", choices=["supplied", "live", "replay"])
    parser.add_argument("--baseline", help="Short measured baseline note when no prior comparable run exists")
    parser.add_argument("--show-json", help="JSON array for any validated Honeycomb show form")
    parser.add_argument("--basis", choices=["source", "background", "interpretation"], default="source")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.name):
        parser.error("Use a simple filename")
    if args.pair and args.baseline:
        parser.error("Use either --pair or --baseline, not both")
    show = ["plain"]
    delta = "Performance was not measured."
    if args.pair:
        if not all([args.metric, args.unit, args.source]):
            parser.error("Provide metric, unit and measurement source")
        a, b = args.pair
        if not all(x.is_finite() and x >= 0 for x in args.pair) or max(a, b) == 0:
            parser.error("Use comparable nonnegative values with a positive maximum")
        show = ["bars", args.metric + " (" + args.unit + ")", ["Before", float(a)], ["After", float(b)]]
        delta = f"{args.source.capitalize()} {args.metric} changed by {b-a:+f} {args.unit}"
        if a:
            delta += f" ({(b-a)*100/a:+.1f}%)"
        delta += "."
    elif args.baseline:
        delta = args.baseline.strip().rstrip(".") + "."
    if args.show_json:
        try:
            parsed_show = json.loads(args.show_json)
        except json.JSONDecodeError as exc:
            parser.error(f"Invalid --show-json: {exc}")
        if not isinstance(parsed_show, list) or not parsed_show:
            parser.error("--show-json must be a non-empty JSON array")
        show = parsed_show
    caption = args.change.rstrip(".") + ". " + delta
    if len(caption) > 140:
        parser.error("Shorten the change or metric to fit Honeycomb's 140-character caption")
    text = caption + (" " + str(a) + " to " + str(b) + " " + args.unit if args.pair else "")
    blocks = [dict(id="o1", text=text, x=.1, y=.1, w=.8, h=.1)]
    ctx = lesson_planner.build_lesson_context(blocks=blocks, flags=dict(quick_explain=True, quick_writer="brief"))
    lesson = lesson_quick_brief.compile_brief(dict(say=caption, basis=args.basis, show=show), ctx)
    fixture = dict(kind="lesson", sources=blocks, source_ids=["o1"], verified_crop=False, input=lesson)
    dest = Path(__file__).resolve().parent / args.name
    dest.with_suffix(".json").write_text(json.dumps(fixture, ensure_ascii=False, indent=2))
    print(lesson["beats"][0]["caption"], flush=True)
    env = os.environ.copy()
    if not env.get("NODE_PATH"):
        for module in (Path.home()/".npm/_npx").glob("*/node_modules/playwright/package.json"):
            env["NODE_PATH"] = str(module.parents[1])
            break
    subprocess.run(["node", str(dest.parent/"card.cjs"), str(dest)], cwd=ROOT, env=env, check=True)


if __name__ == "__main__":
    main()
