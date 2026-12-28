"""Honeycomb Lens — single-stream lesson pipeline (Canvas v2).

One authorized capture + optional question -> ONE streaming Nexus Auto
request -> validated ``lesson_update`` events. This path is not a swarm:
a single provider call per selection. (The legacy parallel multi-agent
pipelines — screen, region, deepen, autopilot — live in swarm_engine.py.)
"""
from concurrent.futures import ThreadPoolExecutor, wait as futures_wait
import json
import os
import threading
import time
import traceback
import uuid

_OFFLINE_VALUES = frozenset({"1", "true", "yes", "on"})
_ASSET_WAIT_TIMEOUT_S = 15.0
_ASSET_WAIT_SLICE_S = 0.05


def _is_offline() -> bool:
    return os.environ.get("HONEYCOMB_CANVAS_OFFLINE", "").strip().lower() in _OFFLINE_VALUES


def _canvas_sig(obj) -> str:
    """Canonical signature used to coalesce redundant lesson_update frames."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def stream_lesson_canvas(context, emit=None, *, client=None, request_id=None, lesson_id=None,
                         on_final=None, image_generator=None) -> dict:
    """Stream one validated teaching-beat lesson as ``lesson_update`` events.

    Entry point for the negotiated Canvas v2 path (``HONEYCOMB_CANVAS_V2=1``
    + per-request ``canvas_v: 2`` + fresh ``request_id``).  Mirrors
    :func:`stream_canvas`: the server assigns ids and revisions, the model
    only ever sees the bounded lesson context, and every emitted snapshot is
    a self-contained cumulative lesson validated by :mod:`lesson_contract`.

    SSE sequence for a successful request:
        lesson_update (rev 1..N-1, final=false, phase preview|partial)
        lesson_asset  (0..K parallel generated illustrations, as each finishes)
        lesson_update (rev N, final=true, phase complete|partial)
        swarm_done    (summary with mode "lesson")

    Failures emit one ``error`` event and stop.  A blank circle (kind
    "circle", empty question) is a full teach request — it never quiet-falls.
    Returns a summary dict (``ok`` True/False).

    Quick Explain (``flags.quick_explain`` set by the server only for an
    authorized v2 circle request) emits at most one complete beat with no
    raster elements and never dispatches illustration jobs. Unsafe envelopes
    are rejected here rather than sanitized; a broken final falls back to the
    last valid partial or a validated recovery lesson.
    """
    import lesson_contract
    import lesson_planner

    raw_emit = emit or (lambda _ev, _d: None)
    emit_lock = threading.Lock()
    client_gone = threading.Event()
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

    rev = 0
    final_sent = False
    done_sent = False
    first_update_ms = None
    last_sig = None
    final_lesson = None
    last_emitted_lesson = None

    dispatched_ids = set()
    pending_futures = {}
    asset_meta = {}
    emitted_asset_ids = set()
    executor = None
    assets_emitted = 0
    asset_latencies = []

    def safe_emit(event, data):
        nonlocal done_sent
        with emit_lock:
            if client_gone.is_set() or done_sent:
                return False
            try:
                raw_emit(event, data)
            except Exception:
                client_gone.set()
                raise
            if event == "swarm_done":
                done_sent = True
            return True

    try:
        ctx = lesson_planner.normalize_lesson_context(context)
    except Exception as exc:
        code = getattr(exc, "code", "INVALID_CONTEXT")
        message = getattr(exc, "message", None) or f"{type(exc).__name__}: {exc}"
        try:
            safe_emit("error", {"error": message, "code": code, "request_id": rid, "lesson_id": lid})
        except Exception:
            pass
        return {"ok": False, "error": message, "code": code, "request_id": rid, "lesson_id": lid, "rev": 0}
    # Preserve the server-authorized crop-only capture across normalization;
    # it is never part of the text planning payload.
    raw_crop_image = context.get("crop_image") if isinstance(context, dict) else None
    if isinstance(raw_crop_image, str) and raw_crop_image and not ctx.get("crop_image"):
        ctx["crop_image"] = raw_crop_image

    quick_mode = lesson_planner.quick_explain_enabled(ctx)
    sid = lesson_planner.source_ids(ctx)
    vcrop = lesson_planner.verified_crop(ctx)
    raw_tone = (ctx.get("flags") or {}).get("tone")
    asset_tone = raw_tone if raw_tone in ("light", "dark") else "light"

    def _resolve_generator():
        if quick_mode or _is_offline():
            return None
        if image_generator is not None:
            return image_generator
        try:
            import image_gen
        except Exception:
            return None
        try:
            if not image_gen.is_configured():
                return None
        except Exception:
            return None
        return image_gen.generate_illustration

    def _emit_asset_result(element_id, fut):
        nonlocal assets_emitted
        if client_gone.is_set():
            return
        meta = asset_meta.get(element_id)
        if not meta:
            return
        try:
            res = fut.result()
        except Exception:
            return
        if not isinstance(res, dict) or not res.get("ok"):
            return
        try:
            elapsed_val = float(res.get("elapsed_ms", 0.0))
        except (TypeError, ValueError):
            elapsed_val = 0.0
        if elapsed_val < 0.0:
            elapsed_val = 0.0
        asset_payload = {
            "v": 2,
            "request_id": rid,
            "lesson_id": lid,
            "element_id": element_id,
            "data_url": res.get("data_url"),
            "width": res.get("width"),
            "height": res.get("height"),
            "elapsed_ms": elapsed_val,
            "cached": bool(res.get("cached")),
            "style": meta["style"],
        }
        alt = meta.get("alt")
        if isinstance(alt, str) and alt:
            asset_payload["alt"] = alt
        checked = lesson_contract.validate_lesson_asset(asset_payload)
        if not checked.get("ok"):
            return
        try:
            with emit_lock:
                if client_gone.is_set() or done_sent or element_id in emitted_asset_ids:
                    return
                try:
                    raw_emit("lesson_asset", checked["asset"])
                except Exception:
                    client_gone.set()
                    return
                emitted_asset_ids.add(element_id)
                assets_emitted += 1
                asset_latencies.append(round(elapsed_val, 1))
        except Exception:
            client_gone.set()

    def _scan_and_dispatch_illustrations(lesson):
        nonlocal executor
        if quick_mode:
            return
        if client_gone.is_set() or done_sent or not isinstance(lesson, dict):
            return
        gen_fn = _resolve_generator()
        if gen_fn is None:
            return
        for beat in lesson.get("beats") or []:
            if not isinstance(beat, dict):
                continue
            for elem in beat.get("elements") or []:
                if not isinstance(elem, dict) or elem.get("t") != "illustration":
                    continue
                elem_id = elem.get("id")
                prompt = elem.get("prompt")
                if (
                    not isinstance(elem_id, str)
                    or not elem_id
                    or not isinstance(prompt, str)
                    or not prompt.strip()
                    or elem.get("src")
                    or elem_id in dispatched_ids
                ):
                    continue
                dispatched_ids.add(elem_id)
                style = elem.get("style") or "editorial_ink"
                aspect = elem.get("aspect") or "4:3"
                alt = elem.get("alt") if isinstance(elem.get("alt"), str) else ""
                asset_meta[elem_id] = {"style": style, "alt": alt}
                if executor is None:
                    executor = ThreadPoolExecutor(max_workers=2)
                try:
                    fut = executor.submit(
                        gen_fn,
                        prompt,
                        style=style,
                        tone=asset_tone,
                        aspect=aspect,
                    )
                except Exception:
                    continue
                pending_futures[elem_id] = fut
                fut.add_done_callback(lambda f, eid=elem_id: _emit_asset_result(eid, f))

    def _drain_pending_assets():
        if not pending_futures:
            return
        deadline = time.monotonic() + _ASSET_WAIT_TIMEOUT_S
        while not client_gone.is_set():
            remaining = [f for f in pending_futures.values() if not f.done()]
            if not remaining:
                break
            left = deadline - time.monotonic()
            if left <= 0:
                break
            futures_wait(remaining, timeout=min(_ASSET_WAIT_SLICE_S, left))
        if client_gone.is_set():
            return
        # Ensure any future that completed right before the deadline has its
        # result emitted before swarm_done (idempotent under emit_lock).
        for eid, fut in list(pending_futures.items()):
            if fut.done():
                _emit_asset_result(eid, fut)

    def _shutdown_executor():
        if executor is not None:
            try:
                executor.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass

    def _quick_envelope_ok(lesson):
        """Quick Explain accepts only one beat with no raster/illustration."""
        if not isinstance(lesson, dict):
            return False
        beats = lesson.get("beats")
        if not isinstance(beats, list) or len(beats) != 1:
            return False
        beat = beats[0]
        if not isinstance(beat, dict):
            return False
        elements = beat.get("elements")
        if not isinstance(elements, list) or not elements:
            return False
        for elem in elements:
            if not isinstance(elem, dict):
                return False
            if elem.get("t") == "illustration" or "src" in elem or "data_url" in elem:
                return False
        return True

    def _phase_for(lesson):
        beats = lesson.get("beats") or []
        if len(beats) <= 1:
            return "preview"
        return "partial"

    def _emit_update(lesson, final, phase=None):
        nonlocal rev, final_sent, first_update_ms, last_sig, final_lesson, last_emitted_lesson
        if done_sent or final_sent or client_gone.is_set():
            return False
        lesson = lesson_planner.lesson_with_source_table(lesson, ctx)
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
            rev -= 1
            return False
        norm = chk["update"]
        if not safe_emit("lesson_update", norm):
            rev -= 1
            return False
        if first_update_ms is None:
            first_update_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        last_sig = _canvas_sig(norm["lesson"])
        last_emitted_lesson = norm["lesson"]
        if final:
            final_sent = True
            final_lesson = norm["lesson"]
        # Dispatch illustrations strictly after the lesson_update referencing them.
        _scan_and_dispatch_illustrations(norm["lesson"])
        return True

    def on_prefix(lesson):
        if final_sent or done_sent or client_gone.is_set() or not isinstance(lesson, dict):
            return
        # Strip planner-internal phase markers before building the envelope.
        clean = {k: v for k, v in lesson.items() if not k.startswith("_")}
        if quick_mode and not _quick_envelope_ok(clean):
            return
        if not (clean.get("beats") or []):
            return
        sig = _canvas_sig(clean)
        if sig == last_sig:
            return  # coalesce redundant snapshot
        _emit_update(clean, False)

    def _error(code, message, detail=None):
        if not final_sent and not done_sent and not client_gone.is_set():
            payload = {
                "error": message,
                "code": code,
                "request_id": rid,
                "lesson_id": lid,
            }
            if detail:
                payload["detail"] = detail
            try:
                safe_emit("error", payload)
            except Exception:
                pass

    usage = {}
    phase = "complete"
    try:
        try:
            lesson = lesson_planner.stream_lesson(client, ctx, on_prefix, usage=usage)
        except Exception as exc:
            if client_gone.is_set():
                return {
                    "ok": False,
                    "error": "client disconnected",
                    "code": "CLIENT_GONE",
                    "request_id": rid,
                    "lesson_id": lid,
                    "rev": rev,
                    "emitted": rev > 0,
                }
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

        if client_gone.is_set():
            return {
                "ok": False,
                "error": "client disconnected",
                "code": "CLIENT_GONE",
                "request_id": rid,
                "lesson_id": lid,
                "rev": rev,
                "emitted": rev > 0,
            }

        if lesson is None:
            # Quiet automatic scan on an empty screen: no visible content.
            try:
                safe_emit("swarm_done", {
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
                    "assets_emitted": 0,
                    "asset_ms": [],
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                })
            except Exception:
                pass
            return {"ok": True, "quiet": True, "request_id": rid, "lesson_id": lid, "rev": rev}

        if isinstance(lesson, dict) and lesson.get("_phase") == "partial":
            phase = "partial"
        clean = {k: v for k, v in lesson.items() if not k.startswith("_")}
        if quick_mode and not _quick_envelope_ok(clean):
            clean = None

        if not final_sent:
            ok = clean is not None and _emit_update(clean, True, phase=phase)
            if not ok and quick_mode and not client_gone.is_set() and last_emitted_lesson is not None:
                # Keep the last valid quick beat rather than dropping the stream.
                ok = _emit_update(last_emitted_lesson, True, phase="partial")
            if not ok and rev == 0 and not client_gone.is_set():
                # Nothing valid was ever emitted: emit an honest recovery lesson.
                recovery = lesson_planner.recovery_lesson(
                    "error", lesson_planner.effective_blocks(ctx), vcrop
                )
                ok = _emit_update(recovery, True, phase="complete")
            if client_gone.is_set():
                return {
                    "ok": False,
                    "error": "client disconnected",
                    "code": "CLIENT_GONE",
                    "request_id": rid,
                    "lesson_id": lid,
                    "rev": rev,
                    "emitted": rev > 0,
                }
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

        lesson_out = final_lesson if final_lesson is not None else (clean or {})
        # Notify with the exact validated lesson that was emitted, so the
        # stored follow-up prior always matches what the reader saw.
        if on_final is not None:
            try:
                on_final(lesson_out)
            except Exception:
                pass
        # Wait (bounded) for any in-flight illustrations before closing the stream.
        _drain_pending_assets()
        if client_gone.is_set():
            return {
                "ok": False,
                "error": "client disconnected",
                "code": "CLIENT_GONE",
                "request_id": rid,
                "lesson_id": lid,
                "rev": rev,
                "emitted": rev > 0,
            }

        wall_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        requests = usage.get("model_requests", 0)
        missing = None if requests else 0
        prompt = usage.get("prompt_tokens", missing)
        completion = usage.get("completion_tokens", missing)
        total = usage.get("total_tokens", missing)
        if total is None and prompt is not None and completion is not None:
            total = prompt + completion
        with emit_lock:
            done_assets_emitted = assets_emitted
            done_asset_ms = list(asset_latencies)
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
            "assets_emitted": done_assets_emitted,
            "asset_ms": done_asset_ms,
            "ttfpo_ms": first_update_ms,
            "elapsed_ms": wall_ms,
            "quick_fallback": bool(usage.get("quick_fallback")),
            "quick_brief_downgraded": bool(usage.get("quick_brief_downgraded")),
        }
        if usage.get("quick_writer"):
            summary["quick_writer"] = usage["quick_writer"]
        ctx_flags = ctx.get("flags") if isinstance(ctx, dict) else None
        if isinstance(ctx_flags, dict) and ctx_flags.get("has_structured_table"):
            summary["structured_table"] = True
            summary["table_reconstruction_ms"] = round(float(ctx_flags.get("table_reconstruction_ms") or 0.0), 1)
            summary["table_model_ms"] = round(float(ctx_flags.get("table_model_ms") or 0.0), 1)
            summary["table_rows"] = int(ctx_flags.get("table_reconstruction_rows") or 0)
            summary["table_columns"] = int(ctx_flags.get("table_reconstruction_columns") or 0)
        try:
            safe_emit("swarm_done", summary)
        except Exception:
            return {
                "ok": False,
                "error": "client disconnected",
                "code": "CLIENT_GONE",
                "request_id": rid,
                "lesson_id": lid,
                "rev": rev,
                "emitted": rev > 0,
            }
        out = {
            "ok": True,
            "request_id": rid,
            "lesson_id": lid,
            "rev": rev,
            "lesson": lesson_out,
            "phase": phase,
            "assets_emitted": done_assets_emitted,
            "asset_ms": done_asset_ms,
            "first_update_ms": first_update_ms,
            "elapsed_ms": wall_ms,
            "quick_fallback": bool(usage.get("quick_fallback")),
            "quick_brief_downgraded": bool(usage.get("quick_brief_downgraded")),
        }
        if usage.get("quick_writer"):
            out["quick_writer"] = usage["quick_writer"]
        return out
    finally:
        _shutdown_executor()
