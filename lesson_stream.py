"""Honeycomb Lens — single-stream lesson pipeline (Canvas v2).

One authorized capture + optional question -> ONE streaming Nexus Auto
request -> validated ``lesson_update`` events. This path is not a swarm:
a single provider call per selection. (The legacy parallel multi-agent
pipelines — screen, region, deepen, autopilot — live in swarm_engine.py.)
"""
import json
import time
import traceback
import uuid


def _canvas_sig(obj) -> str:
    """Canonical signature used to coalesce redundant lesson_update frames."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def stream_lesson_canvas(context, emit=None, *, client=None, request_id=None, lesson_id=None,
                         on_final=None) -> dict:
    """Stream one validated teaching-beat lesson as ``lesson_update`` events.

    Entry point for the negotiated Canvas v2 path (``HONEYCOMB_CANVAS_V2=1``
    + per-request ``canvas_v: 2`` + fresh ``request_id``).  Mirrors
    :func:`stream_canvas`: the server assigns ids and revisions, the model
    only ever sees the bounded lesson context, and every emitted snapshot is
    a self-contained cumulative lesson validated by :mod:`lesson_contract`.

    SSE sequence for a successful request:
        lesson_update (rev 1..N-1, final=false, phase preview|partial)
        lesson_update (rev N, final=true, phase complete|partial)
        swarm_done    (summary with mode "lesson")

    Failures emit one ``error`` event and stop.  A blank circle (kind
    "circle", empty question) is a full teach request — it never quiet-falls.
    Returns a summary dict (``ok`` True/False).
    """
    import lesson_contract
    import lesson_planner

    emit_fn = emit or (lambda _ev, _d: None)
    t0 = time.perf_counter()

    def _clip_id(value, limit):
        if not isinstance(value, str):
            return ""
        value = value.strip()
        return value[:limit] if value else ""

    rid = _clip_id(request_id, lesson_contract.LIMITS["max_request_id"]) or (
        "r-" + uuid.uuid4().hex[:12]
    )
    lid = _clip_id(lesson_id, lesson_contract.LIMITS["max_lesson_id"]) or (
        "l-" + uuid.uuid4().hex[:10]
    )

    try:
        ctx = lesson_planner.normalize_lesson_context(context)
    except Exception as exc:
        code = getattr(exc, "code", "INVALID_CONTEXT")
        message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        emit_fn("error", {"error": message, "code": code, "request_id": rid, "lesson_id": lid})
        return {"ok": False, "error": message, "code": code, "request_id": rid, "lesson_id": lid, "rev": 0}
    # Preserve the server-authorized crop-only capture across normalization;
    # it is never part of the text planning payload.
    raw_crop_image = context.get("crop_image") if isinstance(context, dict) else None
    if isinstance(raw_crop_image, str) and raw_crop_image and not ctx.get("crop_image"):
        ctx["crop_image"] = raw_crop_image

    sid = lesson_planner.source_ids(ctx)
    vcrop = lesson_planner.verified_crop(ctx)

    rev = 0
    final_sent = False
    done_sent = False
    first_update_ms = None
    last_sig = None
    final_lesson = None

    def _phase_for(lesson):
        beats = lesson.get("beats") or []
        if len(beats) <= 1:
            return "preview"
        return "partial"

    def _emit_update(lesson, final, phase=None):
        nonlocal rev, final_sent, first_update_ms, last_sig, final_lesson
        if done_sent or final_sent:
            return False
        rev += 1
        use_phase = phase or _phase_for(lesson)
        update = {
            "v": 2,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "phase": use_phase,
            "final": bool(final),
            "lesson": lesson,
        }
        chk = lesson_contract.validate_lesson_update(
            update, source_ids=sid, verified_crop=vcrop
        )
        if not chk["ok"]:
            if not final:
                rev -= 1
                return False
            return False
        norm = chk["update"]
        emit_fn("lesson_update", norm)
        if first_update_ms is None:
            first_update_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        last_sig = _canvas_sig(norm["lesson"])
        if final:
            final_sent = True
            final_lesson = norm["lesson"]
        return True

    def on_prefix(lesson):
        if final_sent or done_sent or not isinstance(lesson, dict):
            return
        # Strip planner-internal phase markers before building the envelope.
        clean = {k: v for k, v in lesson.items() if not k.startswith("_")}
        if not (clean.get("beats") or []):
            return
        sig = _canvas_sig(clean)
        if sig == last_sig:
            return  # coalesce redundant snapshot
        _emit_update(clean, False)

    def _error(code, message, detail=None):
        if not final_sent and not done_sent:
            payload = {
                "error": message,
                "code": code,
                "request_id": rid,
                "lesson_id": lid,
            }
            if detail:
                payload["detail"] = detail
            emit_fn("error", payload)

    usage = {}
    phase = "complete"
    try:
        lesson = lesson_planner.stream_lesson(client, ctx, on_prefix, usage=usage)
    except Exception as exc:
        code = getattr(exc, "code", None) or "LESSON_ERROR"
        detail = None
        message = getattr(exc, "message", None)
        if message is None:
            # Unexpected internal failure (e.g. a raw TypeError): keep the
            # diagnostic detail local and in the payload's `detail`, and show
            # the reader a short recovery action instead of a Python traceback.
            detail = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
            if code == "LESSON_ERROR":
                message = ("That explanation didn't come through. Circle the part again "
                           "or try a shorter question.")
            else:
                message = detail
        _error(code, message, detail)
        result = {
            "ok": False,
            "error": message,
            "code": code,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "emitted": rev > 0,
        }
        if detail:
            result["detail"] = detail
        return result

    if lesson is None:
        # Quiet automatic scan on an empty screen: no visible content.
        emit_fn("swarm_done", {
            "wall_ms": round((time.perf_counter() - t0) * 1000.0, 1),
            "model_requests": usage.get("model_requests", 0),
            "total_agents": 1,
            "succeeded_agents": 1,
            "failed_agents": 0,
            "mode": "lesson",
            "ok": True,
            "quiet": True,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
        })
        done_sent = True
        return {"ok": True, "quiet": True, "request_id": rid, "lesson_id": lid, "rev": rev}

    if isinstance(lesson, dict) and lesson.get("_phase") == "partial":
        phase = "partial"
    clean = {k: v for k, v in lesson.items() if not k.startswith("_")}

    final_notified = {"count": 0}

    def _notify_final(lesson_dict):
        if on_final is None or not isinstance(lesson_dict, dict):
            return
        final_notified["count"] += 1
        try:
            on_final(lesson_dict)
        except Exception:
            pass

    if not final_sent:
        _notify_final(clean)
        ok = _emit_update(clean, True, phase=phase)
        if not ok and rev == 0:
            # Nothing valid was ever emitted: emit an honest recovery lesson.
            recovery = lesson_planner.recovery_lesson(
                "error", lesson_planner.effective_blocks(ctx), vcrop
            )
            _notify_final(recovery)
            ok = _emit_update(recovery, True, phase="complete")
        if not ok:
            _error("LESSON_ERROR", "could not emit a valid final lesson update")
            return {
                "ok": False,
                "error": "could not emit a valid final lesson update",
                "code": "LESSON_ERROR",
                "request_id": rid,
                "lesson_id": lid,
                "rev": rev,
                "emitted": rev > 0,
            }

    wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    lesson_out = final_lesson if final_lesson is not None else clean
    if final_notified["count"] == 0:
        _notify_final(lesson_out)
    requests = usage.get("model_requests", 0)
    missing = None if requests else 0
    prompt = usage.get("prompt_tokens", missing)
    completion = usage.get("completion_tokens", missing)
    total = usage.get("total_tokens", missing)
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion
    summary = {
        "wall_ms": wall_ms,
        "model_requests": requests,
        "total_agents": 1,
        "requested_agents": 1,
        "succeeded_agents": 1,
        "failed_agents": 0,
        "wave1_agents": 1,
        "wave2_agents": 0,
        "total_prompt_tokens": prompt,
        "total_completion_tokens": completion,
        "total_tokens": total,
        "aggregate_tok_per_s": round(completion * 1000 / wall_ms, 1) if completion is not None and wall_ms else None,
        "estimated_sequential_ms": wall_ms,
        "parallel_speedup": 1.0,
        "models_used": [usage.get("model", "auto")] if requests else [],
        "model_requested": "auto" if requests else None,
        "mode": "lesson",
        "ok": True,
        "request_id": rid,
        "lesson_id": lid,
        "rev": rev,
        "lesson_phase": phase,
        "beat_count": len(lesson_out.get("beats") or []),
        "dropped_beats": usage.get("dropped_beats", 0),
        "ttfpo_ms": first_update_ms,
        "elapsed_ms": wall_ms,
    }
    emit_fn("swarm_done", summary)
    done_sent = True
    return {
        "ok": True,
        "request_id": rid,
        "lesson_id": lid,
        "rev": rev,
        "lesson": lesson_out,
        "phase": phase,
        "first_update_ms": first_update_ms,
        "elapsed_ms": wall_ms,
    }
