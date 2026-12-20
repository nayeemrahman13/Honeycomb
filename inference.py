"""Process-wide chat routing. Keep credentials paired with the selected host."""
import json
import os
from pathlib import Path
import re

PROVIDER = os.getenv("HONEYCOMB_PROVIDER", "nexus")
HOST = "api.fireworks.ai"
PATH = "/inference/v1/chat/completions"
MODEL = "auto"

if PROVIDER == "modal":
    _config = json.loads((Path.home() / ".config/honeycomb/modal.json").read_text())
    HOST = _config["host"]
    if not re.fullmatch(r"[a-z0-9-]+\.[a-z0-9-]+\.modal\.direct", HOST):
        raise ValueError("Invalid Modal endpoint host")
    PATH = "/v1/chat/completions"
    MODEL = _config["model"]
    _modal_key = _config["key"]
    del _config
elif PROVIDER != "nexus":
    raise ValueError("Unknown HONEYCOMB_PROVIDER")


def api_key(key=None):
    if PROVIDER == "modal":
        return _modal_key
    from doe_nexus import load_api_key
    return key or load_api_key()


def chat_body(body):
    if PROVIDER == "nexus":
        return body
    payload = json.loads(body)
    payload["model"] = MODEL
    return json.dumps(payload, ensure_ascii=False).encode()
