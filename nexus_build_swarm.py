"""Honeycomb Fireworks Nexus Build, Audit & Stress-Benchmark Swarm.

Spawns 26 concurrent Fireworks Nexus `model="auto"` (open-weights) agents across 3 waves:
  - Wave A (6 parallel agents): Security, concurrency, Swift 6 & UX audit of Honeycomb's source files.
  - Wave B (17 parallel agents): 16-scenario diagram stress benchmark + 1 live multimodal screen vision test,
    compiled locally via render.py (~15-34 us/SVG) and checked against all 8 svg_lint.py rules.
  - Wave C (3 parallel agents): Buildathon rules & submission readiness review.

Writes verified, reproducible evidence to swarm_eval_report.json.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import statistics
import time

import render
from rich_nexus import RESPONSE_FORMAT as RICH_RESPONSE_FORMAT, SYSTEM_PROMPT as RICH_SYSTEM_PROMPT, validate_rich_plan
from svg_lint import lint_svg
from swarm_engine import (
    SCREEN_VISION_SCHEMA,
    NexusClient,
    _image_part,
    _strict_schema,
    capture_local_macos_screen,
    validate_vision_map,
)

# Legacy name kept as an alias.
SwarmNexusClient = NexusClient

ROOT = Path(__file__).resolve().parent

AUDIT_SCHEMA = _strict_schema(
    "AuditFindingList",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["file", "overall_score", "findings"],
        "properties": {
            "file": {"type": "string"},
            "overall_score": {"type": "integer"},
            "findings": {
                "type": "array",
                "minItems": 0,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["severity", "title", "detail", "fix"],
                    "properties": {
                        "severity": {"type": "string", "enum": ["blocker", "warning", "polish"]},
                        "title": {"type": "string"},
                        "detail": {"type": "string"},
                        "fix": {"type": "string"},
                    },
                },
            },
        },
    },
)

JUDGE_SCHEMA = _strict_schema(
    "JudgeCritique",
    {
        "type": "object",
        "additionalProperties": False,
        "required": ["axis", "score_10", "strength", "gap_or_limit", "actionable_tip"],
        "properties": {
            "axis": {"type": "string"},
            "score_10": {"type": "integer"},
            "strength": {"type": "string"},
            "gap_or_limit": {"type": "string"},
            "actionable_tip": {"type": "string"},
        },
    },
)

AUDIT_TARGETS = [
    ("swarm_engine.py", "Audit thread safety, SSE error handling, coordinate clamping, and strict model='auto' compliance."),
    ("server.py", "Audit HTTP concurrency, chunked SSE flushing, request validation, and CORS/security headers."),
    ("overlay.html", "Audit XSS/SVG safety, click-through hit-region tracking, memory leaks, and Emil Design-Eng polish."),
    ("macos/HoneycombLens.swift", "Audit Swift 6 concurrency, ScreenCaptureKit window exclusion, coordinate flips, and CGEvent safety."),
    ("screen.html", "Audit browser Screen Share lifecycle, canvas ink compositing, SSE error handling, and responsive layout."),
    ("render.py", "Audit XML escaping, deterministic SVG layout bounds, cache safety, and microsecond hot-path efficiency."),
]

STRESS_SCENARIOS = [
    ("FlashAttention IO-Aware Tiling", "Tiles Q, K, V blocks into fast GPU on-chip SRAM (19 TB/s) and computes exact softmax incrementally with online rescaling (m_i, l_i) without materializing the N x N matrix in slow HBM (1.5 TB/s)."),
    ("Async Cache Stampede vs Single-Flight", "When a hot cache key expires, 500 concurrent requests miss simultaneously and hammer the DB. Single-flight coalesces concurrent misses behind one shared in-flight Future."),
    ("Reversible Heat Pump 4-Way Valve", "Refrigerant absorbs heat in the cold evaporator coil, gets compressed to hot high-pressure vapor, releases heat in the condenser, and passes through an expansion valve. A 4-way reversing valve swaps heating and cooling."),
    ("Garbage Disposal Impeller Mechanism", "Uses a spinning turntable with two blunt pivoting impellers that fling scraps centrifugally against a stationary shredder ring—no sharp spinning blades."),
    ("Active Noise Cancellation Phase Inversion", "An external microphone samples ambient sound waves, DSP inverts the waveform by 180 degrees, and the speaker emits anti-noise for destructive interference."),
    ("Arctic Ground Squirrel Hibernation", "Physiological states shift from active euthermy (37 C, 200 bpm) to deep torpor (-2.9 C, 3 bpm, 2% metabolism) with periodic arousal bouts to restore neural homeostasis."),
    ("Induction Cooktop Eddy Currents", "Alternating current in a copper coil creates a rapidly oscillating magnetic field that induces eddy currents directly inside ferromagnetic cookware while the glass stays cool."),
    ("Transformer Causal Attention Mask", "Decoder self-attention masks future token positions with -infinity before softmax so token t can only attend to positions <= t during autoregressive training."),
    ("TCP Congestion Control AIMD", "Additive Increase grows cwnd by 1 MSS per RTT while probing bandwidth; on packet loss, Multiplicative Decrease halves cwnd to prevent network collapse."),
    ("Raft Leader Election Split Vote", "Followers time out with randomized election timers, increment term, vote for themselves, and request votes. Majority wins; split votes trigger a new randomized timeout."),
    ("B-Tree Page Split on Insert", "When a leaf page exceeds capacity, it splits into two half-full pages and promotes the median separator key up to the parent internal node."),
    ("Simpson's Paradox in Clinical Trials", "Treatment A beats B in both mild and severe subgroups, yet B wins pooled overall because A was disproportionately assigned to severe cases."),
    ("CRISPR-Cas9 Double-Strand Cut", "Guide RNA directs Cas9 to a matching 20-nt DNA target adjacent to a PAM sequence; HNH and RuvC nuclease domains cleave both strands."),
    ("mRNA Ribosome Translation Cycle", "Ribosome scans mRNA codons in 5' to 3' direction, matching tRNA anticodons at A-site, forming peptide bonds at P-site, and ejecting spent tRNA at E-site."),
    ("Zero-Copy sendfile Kernel Path", "Traditional read()+write() copies bytes 4 times across kernel/user space. sendfile() transfers data directly from page cache to socket NIC via DMA."),
    ("Differential Gear Cornering Torque", "Spider gears inside the carrier remain static when driving straight, but rotate on their axes during turns so outer wheels spin faster than inner wheels while sharing torque."),
]

JUDGE_AXES = [
    ("Problem & User Value", "Evaluate how clearly Honeycomb Lens solves a real problem for engineers, researchers, and students reading dense screens."),
    ("Fireworks Nexus Integration", "Evaluate how meaningfully Honeycomb uses Fireworks Nexus model='auto' multimodal vision + parallel swarming + microsecond local compilation."),
    ("Honesty, Demoability & Limits", "Evaluate reproducibility, zero-dependency setup, macOS permissions transparency, and video demo punchiness."),
]


def _read_snippet(rel_path: str, max_chars: int = 9000) -> str:
    p = ROOT / rel_path
    if not p.is_file():
        return ""
    txt = p.read_text(encoding="utf-8", errors="replace")
    if len(txt) <= max_chars:
        return txt
    head = txt[: int(max_chars * 0.65)]
    tail = txt[-int(max_chars * 0.35) :]
    return head + "\n\n... [middle truncated for audit budget] ...\n\n" + tail


def run_build_swarm() -> dict:
    client = NexusClient(timeout=35, pool_size=32)
    try:
        t_all0 = time.perf_counter()
        prewarm_n = client.prewarm(24)
        print(f"[nexus-swarm] Pre-warmed {prewarm_n} TLS sockets to api.fireworks.ai (model='auto')", flush=True)

        # ---- Wave A: 6 Parallel Code Audit Agents ----
        print("[nexus-swarm] Wave A: Firing 6 parallel Fireworks Nexus Code Audit agents...", flush=True)
        t_a0 = time.perf_counter()
        audit_results = []

        def _audit_one(rel_path: str, focus: str):
            code = _read_snippet(rel_path)
            prompt = (
                f"You are a senior systems & security auditor reviewing `{rel_path}`.\n"
                f"Focus: {focus}\n"
                "Return strict JSON with file, overall_score (1-10), and up to 3 concise findings "
                "(severity: blocker | warning | polish, each detail <= 120 chars, fix <= 120 chars). "
                "Only report real issues visible in the code."
                f"\n\nSOURCE:\n{code}"
            )
            res = client.chat_json([{"role": "user", "content": prompt}], AUDIT_SCHEMA, max_tokens=1200)
            return {"file": rel_path, **res}

        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = {pool.submit(_audit_one, rp, foc): rp for rp, foc in AUDIT_TARGETS}
            for f in as_completed(futs):
                try:
                    audit_results.append(f.result())
                except Exception as exc:
                    audit_results.append({"file": futs[f], "error": f"{type(exc).__name__}: {exc}"})
        wave_a_ms = round((time.perf_counter() - t_a0) * 1000.0, 1)

        # ---- Wave B: 16 Concurrent Diagram Scenarios + 1 Live Multimodal Screen Vision ----
        print("[nexus-swarm] Wave B: Firing 17 parallel Fireworks Nexus Stress & Vision agents...", flush=True)
        t_b0 = time.perf_counter()
        stress_results = []
        vision_result = None

        try:
            cap = capture_local_macos_screen(max_dim=1024, quality=62)
        except Exception as exc:
            cap = None
            vision_result = {"ok": False, "error": str(exc)}

        def _run_scenario(term: str, excerpt: str):
            res = client.chat_json(
                [
                    {"role": "system", "content": RICH_SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps({"term": term, "excerpt": excerpt}, ensure_ascii=False)},
                ],
                RICH_RESPONSE_FORMAT,
                max_tokens=520,
            )
            plan = validate_rich_plan(res["data"])
            t_svg0 = time.perf_counter_ns()
            raw_svg = render.svg_for_uncached(plan["kind"], term, plan["items"], meta=plan.get("meta"))
            svg_us = round((time.perf_counter_ns() - t_svg0) / 1000.0, 2)
            svg_str = raw_svg.decode("utf-8", "replace") if isinstance(raw_svg, (bytes, bytearray)) else str(raw_svg)
            viols = lint_svg(svg_str)
            return {
                "term": term,
                "ok": True,
                "kind": plan["kind"],
                "theme": plan["theme"],
                "model": res["model"],
                "elapsed_ms": res["elapsed_ms"],
                "svg_us": svg_us,
                "lint_violations": viols,
                "prompt_tokens": res["prompt_tokens"],
                "completion_tokens": res["completion_tokens"],
                "total_tokens": res["total_tokens"],
                "tok_per_s": res["tok_per_s"],
            }

        def _run_live_vision():
            assert cap is not None
            prompt = (
                "Analyze this live macOS screen capture. Return strict JSON with app_context, summary, "
                "free_zones (normalized 0..1), and 2-4 visual targets worth explaining."
            )
            res = client.chat_json(
                [{"role": "user", "content": [{"type": "text", "text": prompt}, _image_part(cap["image_b64"], cap["mime"])]}],
                SCREEN_VISION_SCHEMA,
                max_tokens=960,
            )
            vmap = validate_vision_map(res["data"])
            return {
                "ok": True,
                "app_context": vmap["app_context"],
                "free_zones": len(vmap["free_zones"]),
                "targets": len(vmap["targets"]),
                "model": res["model"],
                "elapsed_ms": res["elapsed_ms"],
                "prompt_tokens": res["prompt_tokens"],
                "completion_tokens": res["completion_tokens"],
                "total_tokens": res["total_tokens"],
                "tok_per_s": res["tok_per_s"],
            }

        with ThreadPoolExecutor(max_workers=17) as pool:
            s_futs = {pool.submit(_run_scenario, t, ex): t for t, ex in STRESS_SCENARIOS}
            v_fut = pool.submit(_run_live_vision) if cap is not None else None
            for f in as_completed(s_futs):
                term = s_futs[f]
                try:
                    stress_results.append(f.result())
                except Exception as exc:
                    stress_results.append({"term": term, "ok": False, "error": f"{type(exc).__name__}: {exc}"})
            if v_fut is not None:
                try:
                    vision_result = v_fut.result()
                except Exception as exc:
                    vision_result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        wave_b_ms = round((time.perf_counter() - t_b0) * 1000.0, 1)

        # ---- Wave C: 3 Parallel Buildathon Judge Critique Agents ----
        print("[nexus-swarm] Wave C: Firing 3 parallel Fireworks Nexus Judge Critique agents...", flush=True)
        t_c0 = time.perf_counter()
        judge_results = []
        ok_stress = [r for r in stress_results if r.get("ok")]
        summary_context = json.dumps({
            "project": "Honeycomb Lens — Native macOS Screen-Reading, Screen-Painting & Computer-Use Autopilot powered by a Parallel Fireworks Nexus model='auto' Multimodal Swarm",
            "wave_a_files_audited": len(audit_results),
            "wave_b_scenarios_ok": f"{len(ok_stress)}/{len(STRESS_SCENARIOS)}",
            "wave_b_wall_ms": wave_b_ms,
            "wave_b_svg_lint_clean": f"{sum(1 for r in ok_stress if not r.get('lint_violations'))}/{len(ok_stress)}",
            "live_vision_ok": bool(vision_result and vision_result.get("ok")),
        }, ensure_ascii=False)

        def _judge_one(axis: str, rubric: str):
            prompt = (
                f"You are a Fireworks Ultra-fast Buildathon judge evaluating axis '{axis}'.\n"
                f"Rubric: {rubric}\nProject evidence: {summary_context}\n"
                "Return strict JSON with axis, score_10 (1-10), strength, gap_or_limit, and actionable_tip."
            )
            res = client.chat_json([{"role": "user", "content": prompt}], JUDGE_SCHEMA, max_tokens=640)
            return res

        with ThreadPoolExecutor(max_workers=3) as pool:
            j_futs = [pool.submit(_judge_one, ax, rb) for ax, rb in JUDGE_AXES]
            for f in as_completed(j_futs):
                try:
                    judge_results.append(f.result())
                except Exception as exc:
                    judge_results.append({"error": str(exc)})
        wave_c_ms = round((time.perf_counter() - t_c0) * 1000.0, 1)

        total_wall_ms = round((time.perf_counter() - t_all0) * 1000.0, 1)

        # Aggregate verified metrics
        all_calls = (
            [r for r in audit_results if "elapsed_ms" in r]
            + ok_stress
            + ([vision_result] if vision_result and vision_result.get("ok") else [])
            + [r for r in judge_results if "elapsed_ms" in r]
        )
        sum_seq_ms = round(sum(float(c["elapsed_ms"]) for c in all_calls), 1)
        total_prompt_tokens = sum(int(c.get("prompt_tokens", 0)) for c in all_calls)
        total_completion_tokens = sum(int(c.get("completion_tokens", 0)) for c in all_calls)
        total_tokens = sum(int(c.get("total_tokens", 0)) for c in all_calls)
        models_used = sorted({str(c.get("model")) for c in all_calls if c.get("model")})
        svg_us_list = [float(r["svg_us"]) for r in ok_stress]
        lint_clean = sum(1 for r in ok_stress if not r.get("lint_violations"))

        report = {
            "model_requested": "auto",
            "reasoning_effort": "none",
            "models_used": models_used,
            "total_agents_succeeded": len(all_calls),
            "total_wall_ms": total_wall_ms,
            "estimated_sequential_ms": sum_seq_ms,
            "parallel_speedup": round(sum_seq_ms / total_wall_ms, 2) if total_wall_ms > 0 else 1.0,
            "total_prompt_tokens": total_prompt_tokens,
            "total_completion_tokens": total_completion_tokens,
            "total_tokens": total_tokens,
            "aggregate_tok_per_s": round(total_completion_tokens / (total_wall_ms / 1000.0), 1) if total_wall_ms > 0 else 0.0,
            "wave_a": {
                "wall_ms": wave_a_ms,
                "files_audited": len(audit_results),
                "results": [
                    {
                        "file": r.get("file"),
                        "elapsed_ms": r.get("elapsed_ms"),
                        "audit": r.get("data"),
                        "error": r.get("error"),
                    }
                    for r in audit_results
                ],
            },
            "wave_b": {
                "wall_ms": wave_b_ms,
                "scenarios_ok": len(ok_stress),
                "scenarios_total": len(STRESS_SCENARIOS),
                "svg_lint_clean": lint_clean,
                "median_svg_us": round(statistics.median(svg_us_list), 2) if svg_us_list else 0.0,
                "total_svg_us": round(sum(svg_us_list), 2),
                "live_screen_vision": vision_result,
                "scenarios": stress_results,
            },
            "wave_c": {
                "wall_ms": wave_c_ms,
                "critiques": [r.get("data") for r in judge_results if r.get("data")],
            },
        }

        out_path = ROOT / "swarm_eval_report.json"
        tmp_path = out_path.with_name(out_path.name + ".tmp")
        tmp_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_path.replace(out_path)

        print("\n=== FIREWORKS NEXUS 26-AGENT BUILD & EVAL SWARM SUMMARY ===")
        print(f"Models routed:      {', '.join(models_used)}")
        print(f"Agents succeeded:   {len(all_calls)} / 26")
        print(f"Total wall time:    {total_wall_ms / 1000:.2f}s (vs {sum_seq_ms / 1000:.2f}s sequential -> {report['parallel_speedup']}x speedup)")
        print(f"Tokens processed:   {total_tokens:,} ({total_completion_tokens:,} completion @ {report['aggregate_tok_per_s']} agg tok/s)")
        print(f"Wave B stress:      {len(ok_stress)}/{len(STRESS_SCENARIOS)} diagrams valid, {lint_clean}/{len(ok_stress)} svg_lint 0-violation, median SVG {report['wave_b']['median_svg_us']} us")
        if vision_result and vision_result.get("ok"):
            print(f"Live screen vision: {vision_result['elapsed_ms']}ms -> {vision_result['app_context']} ({vision_result['free_zones']} free zones, {vision_result['targets']} targets)")
        print(f"\nSaved full evidence to {out_path.name}")
        print("\n--- Wave A Audit Highlights (blockers/warnings) ---")
        for r in report["wave_a"]["results"]:
            aud = r.get("audit") or {}
            score = aud.get("overall_score", "?")
            print(f"  {r['file']} (score {score}/10):")
            for fnd in aud.get("findings") or []:
                if fnd.get("severity") in ("blocker", "warning"):
                    print(f"    [{fnd['severity'].upper()}] {fnd['title']}: {fnd['detail']}")
        return report
    finally:
        client.close()


if __name__ == "__main__":
    run_build_swarm()
