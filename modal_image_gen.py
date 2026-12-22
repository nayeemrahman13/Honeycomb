"""Modal deployment for Honeycomb's SDXL-Turbo illustration service.

Deploys ``stabilityai/sdxl-turbo`` (ungated, 4-step distilled, fp16) on an
L40S GPU with persistent Hugging Face weight caching in a Modal Volume.

Deploy:
    modal deploy modal_image_gen.py
"""

import base64
import hmac
import io
import os
import time
from typing import Any

import modal

try:
    from fastapi import Header
except ImportError:  # Local `modal deploy` CLI does not need FastAPI installed.
    def Header(default=None, **_kwargs):  # type: ignore[misc]
        return default

APP_NAME = "honeycomb-image-gen"
MODEL_ID = "stabilityai/sdxl-turbo"
MODEL_LABEL = "SDXL-Turbo"
VOLUME_NAME = "honeycomb-image-weights"
HF_CACHE_DIR = "/cache/hf"

DEFAULT_WIDTH = 640
DEFAULT_HEIGHT = 480
MIN_DIM = 320
MAX_DIM = 896
DIM_STEP = 16
DEFAULT_STEPS = 4
MIN_STEPS = 1
MAX_STEPS = 8
MAX_PROMPT_CHARS = 2000

app = modal.App(APP_NAME)
weights_volume = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

image = (
    modal.Image.debian_slim(python_version="3.11")
    .env(
        {
            "HF_HOME": HF_CACHE_DIR,
            "HF_HUB_DISABLE_TELEMETRY": "1",
        }
    )
    .pip_install(
        "torch>=2.4.0",
        "diffusers>=0.32.0",
        "transformers>=4.44.0",
        "accelerate>=1.0.0",
        "sentencepiece>=0.2.0",
        "protobuf>=4.25.0",
        "pillow>=10.0.0",
        "fastapi[standard]>=0.115.0",
    )
)


def _clamp_dim(value: Any, default: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        n = int(value) if value is not None else default
    except (TypeError, ValueError):
        return default
    n = max(MIN_DIM, min(MAX_DIM, n))
    return max(MIN_DIM, min(MAX_DIM, round(n / DIM_STEP) * DIM_STEP))


def _clamp_steps(value: Any, default: int = DEFAULT_STEPS) -> int:
    if isinstance(value, bool):
        return default
    try:
        n = int(value) if value is not None else default
    except (TypeError, ValueError):
        return default
    return max(MIN_STEPS, min(MAX_STEPS, n))


def _parse_seed(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value) & 0xFFFFFFFFFFFFFFFF
    except (TypeError, ValueError):
        return None


def _extract_token(headers: Any) -> str:
    direct = (headers.get("x-honeycomb-token") or "").strip()
    if direct:
        return direct
    auth = (headers.get("authorization") or "").strip()
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return ""


@app.cls(
    image=image,
    gpu="L40S",
    scaledown_window=300,
    timeout=180,
    volumes={HF_CACHE_DIR: weights_volume},
)
class FluxGenerator:
    @modal.enter()
    def load_model(self) -> None:
        import torch
        from diffusers import StableDiffusionXLPipeline

        self.pipe = StableDiffusionXLPipeline.from_pretrained(
            MODEL_ID,
            dtype=torch.float16,
            variant="fp16",
        ).to("cuda")
        self.pipe.set_progress_bar_config(disable=True)

        # Commit newly downloaded weights to the persistent Modal Volume.
        weights_volume.commit()

        # Run a tiny warmup inference step so warm requests stay fast.
        warmup_gen = torch.Generator("cuda").manual_seed(0)
        with torch.inference_mode():
            self.pipe(
                prompt="minimal warm ink dot on cream paper",
                width=512,
                height=512,
                num_inference_steps=1,
                guidance_scale=0.0,
                generator=warmup_gen,
            )

    @modal.fastapi_endpoint(method="POST")
    def generate(
        self,
        payload: dict,
        x_honeycomb_token: str | None = Header(default=None, alias="X-Honeycomb-Token"),
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> Any:
        import torch
        from fastapi.responses import JSONResponse

        expected_token = os.environ.get("HONEYCOMB_IMAGE_TOKEN", "").strip()
        if expected_token:
            supplied = _extract_token(
                {
                    "x-honeycomb-token": x_honeycomb_token or "",
                    "authorization": authorization or "",
                }
            )
            if not supplied or not hmac.compare_digest(supplied, expected_token):
                return JSONResponse(
                    status_code=401,
                    content={"ok": False, "error": "unauthorized"},
                )

        if not isinstance(payload, dict):
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": "json body must be an object"},
            )

        raw_prompt = payload.get("prompt")
        if not isinstance(raw_prompt, str) or not raw_prompt.strip():
            return JSONResponse(
                status_code=400,
                content={"ok": False, "error": "prompt is required"},
            )
        prompt = raw_prompt.strip()[:MAX_PROMPT_CHARS]

        # style and tone are accepted for API symmetry; caller builds styled prompt.
        _style = payload.get("style")
        _tone = payload.get("tone")

        width = _clamp_dim(payload.get("width"), DEFAULT_WIDTH)
        height = _clamp_dim(payload.get("height"), DEFAULT_HEIGHT)
        steps = _clamp_steps(payload.get("steps"), DEFAULT_STEPS)
        seed = _parse_seed(payload.get("seed"))

        generator = (
            torch.Generator("cuda").manual_seed(seed) if seed is not None else None
        )

        t0 = time.perf_counter()
        try:
            with torch.inference_mode():
                result = self.pipe(
                    prompt=prompt,
                    width=width,
                    height=height,
                    num_inference_steps=steps,
                    guidance_scale=0.0,
                    generator=generator,
                )
            img = result.images[0]
            buf = io.BytesIO()
            img.save(buf, format="WEBP", quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        except Exception as exc:
            return JSONResponse(
                status_code=500,
                content={"ok": False, "error": f"generation_failed: {type(exc).__name__}"},
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        return {
            "ok": True,
            "mime": "image/webp",
            "b64": b64,
            "width": width,
            "height": height,
            "elapsed_ms": elapsed_ms,
            "model": MODEL_LABEL,
        }
