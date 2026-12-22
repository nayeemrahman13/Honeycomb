#!/usr/bin/env python3
"""Offline challenge for Quick Explain representation routing.

Compares the baseline lesson_planner.choose_representation(ctx) with a tiny
candidate chooser defined only in this file. No network, no model requests.

Usage (from the repo root):
    python3 experiments/quick_routes/evaluate.py --split dev
    python3 experiments/quick_routes/evaluate.py --split blind
    python3 experiments/quick_routes/evaluate.py --split all

The challenge labels and the dev/blind split are fixed in challenge.json and
were pre-registered before the candidate rules were written. Candidate rules
are tuned on dev only; blind is run once after the rules are frozen.
"""

import argparse
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import lesson_planner as lp  # noqa: E402


# ---------------------------------------------------------------------------
# Candidate chooser (experiment only; NOT wired into production)
#
# Uses only signals the baseline chooser ignores or over-trusts:
#   - typed question (definition questions, change-as-variable questions)
#   - ink flag and attached crop with no OCR text
#   - number words, arrow chains, co-variation, two-sided balance, sum/cancel
#   - block relations instead of len(blocks) >= 2 -> network
#   - guarded keyword cues (co-occurring cue terms, digits, or a process verb)
#   - explicit "abstain" instead of arbitrary text/network defaults
# No new topic templates. Structured parsers are reused from lesson_planner.
# ---------------------------------------------------------------------------

ABSTAIN = "abstain"

_DEF_Q_RE = re.compile(
    r"^\s*(what(?:'s|\s+is|\s+are|\s+does|\s+do)\b|define\b|who\s+(?:is|was)\b|"
    r"meaning\s+of\b)",
    re.I,
)
_CHANGE_Q_RE = re.compile(
    r"\b(how\s+does|how\s+do|what\s+happens\s+to)\b.*\b(change|vary|varies|affect|depend)\b",
    re.I,
)
_AS_CHANGE_RE = re.compile(r"\b(as|when|if)\b", re.I)

_NUM_WORDS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6",
    "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12",
}
_NUM_WORD_RE = re.compile(r"\b(" + "|".join(_NUM_WORDS) + r")\b", re.I)

_LINK_RE = re.compile(
    r"\b(connects?\s+to|links?\s+to|leads?\s+to|feeds?|routes?\s+to|sends?\s+to|"
    r"points?\s+to|depends?\s+on|maps?\s+to|attached\s+to|joined\s+to)\b",
    re.I,
)
_ARROW_CHAIN_RE = re.compile(r"\w+\s*(?:->|→|=>)\s*\w+.*(?:->|→|=>)\s*\w+")
_SUM_CANCEL_RE = re.compile(
    r"\b(cancel(?:s|led|ing)?\s+out|sum\s+(?:is|to)\s+(?:0|zero)|superpos\w*)\b",
    re.I,
)
_OPPOSITE_RE = re.compile(r"\bopposite\b", re.I)
_TWO_SIDED_RE = re.compile(r"\b(both\s+sides|two\s+sides|either\s+side|pivot|around\s+(?:a|its)\s+\w+)\b", re.I)
_BALANCE_RE = re.compile(r"\b(balanc\w*|equal|match\w*|same)\b", re.I)

_UP_RE = re.compile(r"\b(rises?|rose|grows?|grew|increases?|increasing|goes\s+up|go\s+up|climbs?|more|higher)\b", re.I)
_DOWN_RE = re.compile(r"\b(falls?|fell|drops?|dropped|decreases?|decreasing|goes\s+down|go\s+down|less|fewer|lower)\b", re.I)
_COVARY_CONN_RE = re.compile(r"(\bas\b|\bwhen\b|\bif\b|\bthan\b|%|per\b)", re.I)

_PROCESS_VERB_RE = re.compile(
    r"\b(moves?|moves?\s+across|cross(?:es|ing)?|flows?|carries|carried|bends?|"
    r"splits?|separates?|drifts?|transfers?|exerts?|pushes?|pulls?|rises?|falls?|"
    r"enters?|leaves?|heats?|cools?|expands?|contracts?|compresses?|binds?|bonds?|"
    r"attracts?|repels?|emits?|absorbs?|reflects?|refracts?|tilts?|tips?)\b",
    re.I,
)

_SECOND_PERSPECTIVE_RE = re.compile(
    r"\b(audience|reader|others|other\s+characters|unaware|does\s+not\s+know|"
    r"doesn't\s+know|do\s+not\s+know|public|hidden|only)\b",
    re.I,
)
_KNOW_VERB_RE = re.compile(
    r"\b(learns?|learned|knows?|knew|unaware|does\s+not\s+know|do\s+not\s+know)\b",
    re.I,
)
_CONTRAST_RE = re.compile(r"\b(but|while|whereas|however)\b", re.I)
_LABELLED_PERSPECTIVE_RE = re.compile(
    r"\((?:[^()]*\b(?:public|hidden|reader\s+only|audience\s+only|aside|unaware)\b[^()]*)\)",
    re.I,
)
_COPULA_RE = re.compile(
    r"\b(is|are|was|were|means|refers\s+to|stands\s+for|describes|defined\s+as)\b",
    re.I,
)


def _abstain(reason):
    return {"kind": ABSTAIN, "reason": reason}


def _norm_numbers(text):
    return _NUM_WORD_RE.sub(lambda m: _NUM_WORDS[m.group(1).lower()], text or "")


def _cue_terms(pattern, text):
    return {m.group(0).lower() for m in pattern.finditer(text or "")}


def _cue_supported(pattern, text):
    """A topic keyword alone is not enough. Accept a cue kind when at least
    two distinct cue terms co-occur, or the text carries digits/notation, or
    a concrete process verb. This rejects figurative single-noun uses."""
    terms = _cue_terms(pattern, text)
    if not terms:
        return False
    if len(terms) >= 2:
        return True
    if re.search(r"\d", text or ""):
        return True
    return bool(_PROCESS_VERB_RE.search(text or ""))


def _candidate_sequence(blocks, text):
    numbered = []
    for b in blocks:
        t = (b.get("text") or "").strip()
        m = lp._NUMBERED_LINE_RE.match(t) or lp._ORDINAL_LINE_RE.match(t)
        if m:
            numbered.append(m.group(2).strip())
    if len(numbered) >= 2:
        return lp.parse_sequence_spec(blocks, text)
    if not lp._ELIMINATION_CUE_RE.search(text or ""):
        return None
    # Require an explicit step connector; two unrelated sentences that happen
    # to contain "discard"/"halved" are not an ordered procedure.
    if len(lp._sequence_clauses(text or "")) < 2:
        return None
    return lp.parse_sequence_spec(blocks, text)


def _candidate_viewpoints(blocks, text):
    spec = lp.parse_viewpoint_spec(blocks, text)
    if spec and _SECOND_PERSPECTIVE_RE.search(text or ""):
        return spec
    if _CONTRAST_RE.search(text or "") and _SECOND_PERSPECTIVE_RE.search(text or "") \
            and _KNOW_VERB_RE.search(text or ""):
        return lp.parse_viewpoint_spec(blocks, text) or {
            "labels": ("What is public", "What is hidden"),
        }
    labelled = _LABELLED_PERSPECTIVE_RE.findall(text or "")
    if len(labelled) >= 2:
        return lp.parse_viewpoint_spec(blocks, text) or {
            "labels": ("What is public", "What is hidden"),
        }
    return None


def _candidate_partition(text):
    spec = lp.parse_partition_spec(text)
    if not spec:
        return None
    # A split into a single group is not a partition control.
    if spec["groups"]["start"] < 2 or spec["items"] < 4:
        return None
    return spec


def candidate_choose(ctx):
    blocks = lp.effective_blocks(ctx)
    question = (ctx.get("question") or "").strip()
    ink = bool((ctx.get("flags") or {}).get("has_user_ink"))
    crop_attached = bool(lp.crop_image_for_model(ctx))

    source_text = lp.selection_text(ctx) if blocks else ""

    # 1. No OCR text: the crop/ink or the typed question is all we have.
    if not source_text.strip():
        if question and lp.detect_equation(question):
            return {"kind": "equation",
                    "reason": "no OCR text; typed question is self-contained equation notation"}
        if crop_attached or ink:
            return _abstain("visual-only selection (crop/ink) with no OCR text; cannot route on text")
        if question:
            text = question
        else:
            return _abstain("empty selection")
    else:
        text = source_text

    # 2. User ink: OCR text describes the printed page, not what was drawn.
    if ink:
        return _abstain("user ink present; OCR text does not describe the circled/inked target")

    # 3. Definition/terminology questions override a relationship source.
    if question and _DEF_Q_RE.search(question):
        return {"kind": "text", "reason": "definition/terminology question overrides source relationship"}

    norm = _norm_numbers(text)

    # 4. Structured parsers (reused from the baseline).
    part = _candidate_partition(norm)
    if part:
        return {"kind": "partition", "reason": "shared resources with a non-trivial grouping"}
    seq = _candidate_sequence(blocks, norm)
    if seq:
        return {"kind": "sequence", "reason": "ordered elimination with step structure"}
    vp = _candidate_viewpoints(blocks, text)
    if vp:
        return {"kind": "viewpoints", "reason": "differing knowledge across two perspectives"}
    fn = lp.parse_function_spec(text, blocks)
    if fn:
        return {"kind": "plot", "reason": "changing function: a quantity varies with x"}
    eq = lp.find_equation(ctx)
    if eq:
        return {"kind": "equation", "reason": "an equation to solve step by step"}

    # 5. Structural relationship cues missing from the baseline.
    if _ARROW_CHAIN_RE.search(text) or (
            len(blocks) >= 2 and len(_LINK_RE.findall(text)) >= 2):
        return {"kind": "network", "reason": "explicit link/arrow chain between parts"}
    if _SUM_CANCEL_RE.search(text) or (
            _OPPOSITE_RE.search(text) and re.search(r"\b(sum|cancel|zero|interfere\w*)\b", text, re.I)):
        return {"kind": "plot", "reason": "opposite inputs whose sum/cancellation is the relationship"}
    if _TWO_SIDED_RE.search(text) and _BALANCE_RE.search(text):
        return {"kind": "stage", "reason": "two-sided balance around a pivot"}
    if question and _CHANGE_Q_RE.search(question) and _AS_CHANGE_RE.search(question):
        return {"kind": "plot", "reason": "question asks how one quantity changes with another"}
    up = bool(_UP_RE.search(text))
    down = bool(_DOWN_RE.search(text))
    if up and down and _COVARY_CONN_RE.search(text):
        return {"kind": "plot", "reason": "co-varying quantities stated in the source"}

    # 6. Guarded topic-cue kinds (baseline order preserved).
    for kind, pattern, reason in (
        ("particles", lp._PARTICLES_CUE_RE, "kinetic particle process"),
        ("stage", lp._STAGE_CUE_RE, "physical mechanism"),
        ("artwork", lp._ARTWORK_CUTAWAY_RE, "scientific cutaway"),
        ("illustration", lp._ILLUSTRATION_CUE_RE, "concrete physical scene"),
    ):
        if _cue_supported(pattern, text):
            return {"kind": kind, "reason": reason}

    # 7. Formula-like text the linear equation parser rejects (e.g. KE = 1/2 m v^2).
    if "=" in text and re.search(r"\d", text) and re.search(r"[+\-*/^=]", text):
        return {"kind": "equation", "reason": "formula with equality and arithmetic notation"}

    # 8. Default: definitional statement -> text; otherwise explicit abstain.
    if _COPULA_RE.search(text):
        return {"kind": "text", "reason": "definitional/plain statement with no relationship cue"}
    return _abstain("no relationship cue; defer to the broad planner")


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

def _mk_blocks(texts):
    return [{"id": "o%d" % (i + 1), "text": t, "x": 0.2, "y": 0.3 + 0.05 * i,
             "w": 0.5, "h": 0.02} for i, t in enumerate(texts or [])]


def build_ctx(example):
    blocks = _mk_blocks(example.get("blocks"))
    selection = example.get("selection")
    if selection is not None:
        selection = dict(selection)
        selection["ocr_blocks"] = _mk_blocks(selection.get("ocr_blocks"))
    crop = "data:image/png;base64,AAAA" if example.get("crop_image") else ""
    return lp.build_lesson_context(
        kind="circle", question=example.get("question") or "", blocks=blocks,
        selection=selection, flags=example.get("flags") or {}, crop_image=crop,
    )


def run_split(data, split):
    examples = [e for e in data["examples"] if split == "all" or e["split"] == split]
    rows = []
    for ex in examples:
        ctx = build_ctx(ex)
        base = lp.choose_representation(ctx)
        cand = candidate_choose(ctx)
        acceptable = set(ex["acceptable"])
        rows.append({
            "id": ex["id"], "group": ex["group"], "split": ex["split"],
            "domain": ex["domain"], "variant": ex["variant"],
            "acceptable": sorted(acceptable),
            "baseline": base["kind"], "baseline_reason": base["reason"],
            "candidate": cand["kind"], "candidate_reason": cand["reason"],
            "baseline_ok": base["kind"] in acceptable,
            "candidate_ok": cand["kind"] in acceptable,
            "candidate_over_abstain": cand["kind"] == ABSTAIN and ABSTAIN not in acceptable,
            "baseline_default_text_fail": base["kind"] == "text" and "text" not in acceptable,
        })
    return rows


def summarize(rows):
    n = len(rows)
    groups = {}
    for r in rows:
        groups.setdefault(r["group"], []).append(r)

    def rate(k, d):
        return "%d/%d (%.1f%%)" % (k, d, (100.0 * k / d) if d else 0.0)

    base_ok = sum(1 for r in rows if r["baseline_ok"])
    cand_ok = sum(1 for r in rows if r["candidate_ok"])
    base_abstain = sum(1 for r in rows if r["baseline"] == ABSTAIN)
    cand_abstain = sum(1 for r in rows if r["candidate"] == ABSTAIN)
    cand_over = sum(1 for r in rows if r["candidate_over_abstain"])
    base_text_fail = sum(1 for r in rows if r["baseline_default_text_fail"])
    base_net_fail = sum(1 for r in rows if r["baseline"] == "network" and "network" not in r["acceptable"])
    group_consistency = {g: all(r["candidate_ok"] for r in rs) for g, rs in groups.items()}
    base_group_consistency = {g: all(r["baseline_ok"] for r in rs) for g, rs in groups.items()}
    return {
        "n_examples": n,
        "n_groups": len(groups),
        "baseline_agreement": rate(base_ok, n),
        "candidate_agreement": rate(cand_ok, n),
        "baseline_group_consistency": rate(sum(base_group_consistency.values()), len(groups)),
        "candidate_group_consistency": rate(sum(group_consistency.values()), len(groups)),
        "baseline_abstain": base_abstain,
        "candidate_abstain": cand_abstain,
        "candidate_appropriate_abstain": cand_abstain - cand_over,
        "candidate_over_abstain": cand_over,
        "baseline_default_text_failures": base_text_fail,
        "baseline_arbitrary_network_failures": base_net_fail,
        "baseline_failures": [r["id"] for r in rows if not r["baseline_ok"]],
        "candidate_failures": [r["id"] for r in rows if not r["candidate_ok"]],
        "baseline_ok_candidate_fail": [r["id"] for r in rows if r["baseline_ok"] and not r["candidate_ok"]],
        "baseline_fail_candidate_ok": [r["id"] for r in rows if not r["baseline_ok"] and r["candidate_ok"]],
        "both_fail": [r["id"] for r in rows if not r["baseline_ok"] and not r["candidate_ok"]],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", choices=("dev", "blind", "all"), default="dev")
    parser.add_argument("--data", default=os.path.join(HERE, "challenge.json"))
    parser.add_argument("--json", default="")
    args = parser.parse_args()

    with open(args.data, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    with open(os.path.join(ROOT, "lesson_planner.py"), "rb") as fh:
        chooser_hash = hashlib.sha256(fh.read()).hexdigest()[:16]

    rows = run_split(data, args.split)
    summary = summarize(rows)
    summary["chooser_sha256_16"] = chooser_hash
    summary["split"] = args.split

    print("Quick routes challenge (%s) | chooser sha256[:16]=%s" % (args.split, chooser_hash))
    for key in (
        "n_examples", "n_groups", "baseline_agreement", "candidate_agreement",
        "baseline_group_consistency", "candidate_group_consistency",
        "baseline_abstain", "candidate_abstain", "candidate_appropriate_abstain",
        "candidate_over_abstain", "baseline_default_text_failures",
        "baseline_arbitrary_network_failures", "baseline_failures", "candidate_failures",
        "baseline_ok_candidate_fail", "baseline_fail_candidate_ok", "both_fail",
    ):
        print("  %-38s %s" % (key + ":", summary[key]))
    print("\n  per-example:")
    for r in rows:
        mark_b = "ok " if r["baseline_ok"] else "FAIL"
        mark_c = "ok " if r["candidate_ok"] else "FAIL"
        print("  %-22s %-9s %-5s base=%-12s[%s] cand=%-12s[%s] accept=%s" % (
            r["id"], r["split"], r["variant"][:5], r["baseline"], mark_b,
            r["candidate"], mark_c, ",".join(r["acceptable"])))

    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump({"summary": summary, "rows": rows}, fh, indent=2, ensure_ascii=False)
        print("\nwrote %s" % args.json)


if __name__ == "__main__":
    main()
