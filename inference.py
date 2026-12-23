"""Process-wide chat routing. Keep credentials paired with the selected host."""
import json
import os
from pathlib import Path
import re

PROVIDER = os.getenv("HONEYCOMB_PROVIDER", "modal")
if PROVIDER == "nexus":
    HOST = "api.fireworks.ai"
    PATH = "/inference/v1/chat/completions"
    MODEL = "auto"
elif PROVIDER == "modal":
    PATH = "/v1/chat/completions"
    try:
        _config = json.loads((Path.home() / ".config/honeycomb/modal.json").read_text())
    except FileNotFoundError:
        # Offline tools can import without credentials. Never fall back to Nexus.
        HOST = "unconfigured.invalid"
        MODEL = "unconfigured"
        _modal_key = None
    else:
        HOST = _config["host"]
        if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.modal\.direct", HOST):
            raise ValueError("Invalid Modal endpoint host")
        MODEL = _config["model"]
        _modal_key = _config["key"]
        del _config
else:
    raise ValueError("Unknown HONEYCOMB_PROVIDER")


def api_key(key=None):
    if PROVIDER == "modal":
        if not _modal_key:
            raise ValueError("Configure ~/.config/honeycomb/modal.json or set HONEYCOMB_PROVIDER=nexus")
        return _modal_key
    from doe_nexus import load_api_key
    return key or load_api_key()


def chat_body(body):
    if PROVIDER == "nexus":
        return body
    payload = json.loads(body)
    payload["model"] = MODEL
    return json.dumps(payload, ensure_ascii=False).encode()
