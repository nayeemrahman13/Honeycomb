#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
SWIFT_SRC="$ROOT_DIR/macos/HoneycombLens.swift"
# A real .app bundle gives macOS a stable TCC identity (bundle id + signature)
# and its own "responsible process", so Screen Recording / Accessibility /
# Input Monitoring grants stick to Lens instead of to the terminal.
APP="$ROOT_DIR/macos/HoneycombLens.app"
PLIST="$APP/Contents/Info.plist"
BIN="$APP/Contents/MacOS/HoneycombLens"
PORT="${HONEYCOMB_PORT:-8765}"
PYTHON_BIN="${PYTHON:-python3}"
SERVER_PID=""
INSTANCE_ID=""
HEALTH_ERR=""

usage() {
  cat <<'EOF'
Usage: ./launch_lens.sh [options]

Launches the Honeycomb Lens native macOS overlay and (when no healthy server is
already listening on the port) the local swarm server (Modal by default).

Options:
  --port N          Server port (default: $HONEYCOMB_PORT or 8765)
  --nexus-model ID  Use a Fireworks model ID for v2 lessons (default auto)
  --modal           Use Modal (default) with ~/.config/honeycomb/modal.json
  --simple-dock     Enable the simplified Lens dock (HONEYCOMB_SIMPLE_DOCK=1)
  --canvas          Enable the negotiated Intelligent Canvas path (HONEYCOMB_CANVAS=1)
  --canvas-v2       Enable generative diagrams / teaching beats
                    (HONEYCOMB_CANVAS_V2=1; takes precedence over --canvas
                    when the overlay negotiates)
  --offline-canvas  Plan canvas scenes locally without a model call
                    (implies --canvas; sets HONEYCOMB_CANVAS=1 and
                    HONEYCOMB_CANVAS_OFFLINE=1, which also enables v2
                    offline lesson planning)
  --quick-explain   Enable opt-in Quick Explain for v2 Circle
                    (implies --canvas-v2; sets HONEYCOMB_QUICK_EXPLAIN=1 and
                    HONEYCOMB_CANVAS_V2=1)
  --quick-brief     Enable the experimental compact Quick Explain brief writer
                    (implies --quick-explain --canvas-v2; sets
                    HONEYCOMB_QUICK_WRITER=brief)
  --adaptive-thinking  Use low reasoning for selected tasks (requires --modal, implies --quick-brief)
  --jev-thinking   Route locally first. Send uncertain questions and selected text to Jev via OpenRouter
                   (implies --adaptive-thinking, requires --modal and OPENROUTER_API_KEY)
  -h, --help        Show this help

Environment variables (equivalent to the flags):
  HONEYCOMB_PORT, HONEYCOMB_SIMPLE_DOCK=1, HONEYCOMB_CANVAS=1,
  HONEYCOMB_CANVAS_V2=1, HONEYCOMB_CANVAS_OFFLINE=1, HONEYCOMB_QUICK_EXPLAIN=1,
  HONEYCOMB_QUICK_WRITER=brief, HONEYCOMB_QUICK_BRIEF=1, HONEYCOMB_ADAPTIVE_THINKING=1

Rollout notes:
  - The launcher reuses an existing server on the chosen port ONLY when its
    /api/health matches the requested capabilities (simple_dock, canvas_v1,
    canvas_v2, offline, quick_explain) and reports an instance_id. A server
    advertising quick_explain is never reused by a launch that did not request
    --quick-explain.  Otherwise it exits with
    an error; use a fresh, unused port for each interactive run, e.g.:
      HONEYCOMB_PORT=8876 HONEYCOMB_SIMPLE_DOCK=1 HONEYCOMB_CANVAS_V2=1 ./launch_lens.sh
  - Check capabilities at http://127.0.0.1:<port>/api/health
    ("simple_dock": true, "canvas_v1": true, "canvas_v2": true, "offline":
    true appear only when enabled; "instance_id" identifies the server
    instance).
  - With both switches off, the original dock, SSE events, shortcuts and
    click-through are preserved. Roll back by unsetting the switches and
    restarting the server that owns the port.
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port)
      if [[ $# -lt 2 ]]; then echo "[honeycomb] --port needs a value" >&2; exit 2; fi
      PORT="$2"
      shift 2
      ;;
    --port=*)
      PORT="${1#*=}"
      shift
      ;;
    --nexus-model)
      export HONEYCOMB_NEXUS_MODEL="${2:?Expected a Fireworks model ID}"
      export HONEYCOMB_PROVIDER=nexus
      shift 2
      ;;
    --modal)
      export HONEYCOMB_PROVIDER=modal
      shift
      ;;
    --simple-dock)
      export HONEYCOMB_SIMPLE_DOCK=1
      shift
      ;;
    --canvas)
      export HONEYCOMB_CANVAS=1
      shift
      ;;
    --canvas-v2)
      export HONEYCOMB_CANVAS_V2=1
      shift
      ;;
    --offline-canvas)
      export HONEYCOMB_CANVAS=1
      export HONEYCOMB_CANVAS_OFFLINE=1
      shift
      ;;
    --quick-explain)
      export HONEYCOMB_QUICK_EXPLAIN=1
      export HONEYCOMB_CANVAS_V2=1
      shift
      ;;
    --jev-thinking)
      export HONEYCOMB_JEV_THINKING=1
      shift
      ;;
    --adaptive-thinking)
      export HONEYCOMB_ADAPTIVE_THINKING=1
      shift
      ;;
    --quick-brief)
      export HONEYCOMB_QUICK_WRITER=brief
      export HONEYCOMB_QUICK_EXPLAIN=1
      export HONEYCOMB_CANVAS_V2=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "[honeycomb] unknown option: $1 (try --help)" >&2
      exit 2
      ;;
  esac
done

export HONEYCOMB_PROVIDER="${HONEYCOMB_PROVIDER:-modal}"

# Offline canvas only makes sense on the Canvas path: never let it fall through
# to the legacy routes (which would use the live model).
if [[ "${HONEYCOMB_CANVAS_OFFLINE:-}" == "1" ]]; then
  export HONEYCOMB_CANVAS=1
fi

if [[ "${HONEYCOMB_JEV_THINKING:-}" == "1" ]]; then
  if ! (cd "$ROOT_DIR" && "$PYTHON_BIN" -c 'import jev_thinking; raise SystemExit(not jev_thinking.api_key())'); then
    echo "Jev thinking requires OPENROUTER_API_KEY in the environment or project .env." >&2
    exit 2
  fi
  export HONEYCOMB_ADAPTIVE_THINKING=1
fi
if [[ "${HONEYCOMB_ADAPTIVE_THINKING:-}" == "1" ]]; then
  if [[ "${HONEYCOMB_PROVIDER:-}" != "modal" || "${HONEYCOMB_CANVAS_OFFLINE:-}" == "1" ]]; then
    echo "Adaptive thinking requires live --modal." >&2
    exit 2
  fi
  export HONEYCOMB_QUICK_WRITER=brief
fi

# Quick Explain is a v2 Circle mode: never enable it without Canvas v2.
if [[ "${HONEYCOMB_QUICK_BRIEF:-}" == "1" || "${HONEYCOMB_QUICK_WRITER:-}" == "brief" ]]; then
  export HONEYCOMB_QUICK_WRITER=brief
  export HONEYCOMB_QUICK_EXPLAIN=1
  export HONEYCOMB_CANVAS_V2=1
fi
if [[ "${HONEYCOMB_QUICK_EXPLAIN:-}" == "1" ]]; then
  export HONEYCOMB_CANVAS_V2=1
fi

# The server intentionally outlives the overlay window so the app can be
# reopened from Finder or the Dock and still reach it. Stop it with:
#   lsof -ti tcp:$PORT | xargs kill
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    echo "[honeycomb] Server still running on http://127.0.0.1:${PORT} (lsof -ti tcp:${PORT} | xargs kill to stop)."
  fi
}
trap cleanup EXIT

# Verify a /api/health response against the requested capabilities and capture
# the server's instance_id. Returns non-zero (with HEALTH_ERR set) on mismatch.
verify_health() {
  local raw out
  HEALTH_ERR=""
  INSTANCE_ID=""
  raw="$(curl -sf --max-time 2 "http://127.0.0.1:${PORT}/api/health" 2>/dev/null || true)"
  if [[ -z "$raw" ]]; then
    HEALTH_ERR="no healthy response from http://127.0.0.1:${PORT}/api/health"
    return 1
  fi
  out="$(HC_JSON="$raw" \
         HC_NEED_DOCK="${HONEYCOMB_SIMPLE_DOCK:-}" \
         HC_NEED_CANVAS="${HONEYCOMB_CANVAS:-}" \
         HC_NEED_CANVAS_V2="${HONEYCOMB_CANVAS_V2:-}" \
         HC_NEED_OFFLINE="${HONEYCOMB_CANVAS_OFFLINE:-}" \
         HC_NEED_QUICK_EXPLAIN="${HONEYCOMB_QUICK_EXPLAIN:-}" \
         HC_NEED_QUICK_WRITER="${HONEYCOMB_QUICK_WRITER:-}" \
         "$PYTHON_BIN" - <<'PY' 2>/dev/null || true
import json, os
try:
    data = json.loads(os.environ.get("HC_JSON", ""))
except Exception:
    print("ERR health response was not valid JSON")
    raise SystemExit(1)
if not isinstance(data, dict) or data.get("ok") is not True:
    print("ERR health response is not ok")
    raise SystemExit(1)
if data.get("provider", "nexus") != os.environ["HONEYCOMB_PROVIDER"]:
    print("ERR server uses a different inference provider")
    raise SystemExit(1)
if data.get("provider", "nexus") == "nexus" and data.get("lesson_model", "auto") != (os.getenv("HONEYCOMB_NEXUS_MODEL", "").strip() or "auto"):
    print("ERR server uses a different Nexus lesson model")
    raise SystemExit(1)
iid = data.get("instance_id")
if not isinstance(iid, str) or not iid.strip():
    print("ERR server does not report an instance_id")
    raise SystemExit(1)
checks = (
    ("HC_NEED_DOCK", "simple_dock"),
    ("HC_NEED_CANVAS", "canvas_v1"),
    ("HC_NEED_CANVAS_V2", "canvas_v2"),
    ("HC_NEED_OFFLINE", "offline"),
    ("HC_NEED_QUICK_EXPLAIN", "quick_explain"),
)
for env_key, field in checks:
    if os.environ.get(env_key) == "1" and data.get(field) is not True:
        print("ERR server does not report required capability: %s" % field)
        raise SystemExit(1)
# Never let a default launch silently reuse a Quick Explain server.
if os.environ.get("HC_NEED_QUICK_EXPLAIN") != "1" and data.get("quick_explain") is True:
    print("ERR server has quick_explain enabled but this launch did not request it")
    raise SystemExit(1)
if (os.getenv("HONEYCOMB_ADAPTIVE_THINKING", "").lower() in ("1", "true", "yes", "on")) != (data.get("adaptive_thinking") is True):
    print("ERR server adaptive_thinking setting differs from this launch")
    raise SystemExit(1)
if (os.getenv("HONEYCOMB_JEV_THINKING", "").lower() in ("1", "true", "yes", "on")) != (data.get("jev_thinking") is True):
    print("ERR server jev_thinking setting differs from this launch")
    raise SystemExit(1)
if data.get("jev_thinking") and not data.get("jev_local_first"):
    print("ERR server lacks local-first Jev routing")
    raise SystemExit(1)
need_writer = os.environ.get("HC_NEED_QUICK_WRITER", "").strip().lower()
got_writer = data.get("quick_writer")
if need_writer == "brief" and got_writer != "brief":
    print("ERR server does not report required quick_writer: brief")
    raise SystemExit(1)
if need_writer != "brief" and got_writer == "brief":
    print("ERR server has quick_writer=brief enabled but this launch did not request it")
    raise SystemExit(1)
print("OK " + iid.strip())
PY
)"
  if [[ "$out" != OK\ * ]]; then
    HEALTH_ERR="${out#ERR }"
    if [[ -z "$HEALTH_ERR" || "$HEALTH_ERR" == "$out" ]]; then
      HEALTH_ERR="could not verify /api/health (is python3 available?)"
    fi
    return 1
  fi
  INSTANCE_ID="${out#OK }"
  return 0
}

if [[ ! -x "$BIN" || "$SWIFT_SRC" -nt "$BIN" || "$PLIST" -nt "$BIN" ]]; then
  echo "[honeycomb] Compiling native macOS Swift 6 overlay..."
  mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
  swiftc -O -parse-as-library "$SWIFT_SRC" -o "$BIN" \
    -framework AppKit \
    -framework WebKit \
    -framework ScreenCaptureKit \
    -framework Vision \
    -framework Carbon \
    -framework UniformTypeIdentifiers
  # Sign with a stable identity so macOS permissions (Screen Recording,
  # Accessibility, Input Monitoring) survive rebuilds instead of resetting.
  SIGN_IDENTITY="${HONEYCOMB_SIGN_IDENTITY:-}"
  if [[ -z "$SIGN_IDENTITY" ]]; then
    SIGN_IDENTITY="$(security find-identity -v -p codesigning 2>/dev/null | grep -o '"Developer ID Application:[^"]*"' | head -1 | tr -d '"' || true)"
  fi
  if [[ -n "$SIGN_IDENTITY" ]]; then
    codesign --force --deep --sign "$SIGN_IDENTITY" --identifier "com.honeycomb.lens" "$APP"
    echo "[honeycomb] Signed $APP with $SIGN_IDENTITY"
  else
    codesign --force --deep --sign - --identifier "com.honeycomb.lens" "$APP" 2>/dev/null || true
    echo "[honeycomb] Warning: no Developer ID found; signed ad-hoc (permissions may reset on rebuild)" >&2
  fi
  echo "[honeycomb] Built $BIN"
fi

HEALTH_URL="http://127.0.0.1:${PORT}/api/health"
if ! curl -sf --max-time 2 "$HEALTH_URL" >/dev/null 2>&1; then
  echo "[honeycomb] Starting ${HONEYCOMB_PROVIDER} swarm server on 127.0.0.1:${PORT}..."
  # Python.org installs ship without CA certs; point at certifi so HTTPS works.
  export SSL_CERT_FILE="$("$PYTHON_BIN" -c 'import certifi; print(certifi.where())' 2>/dev/null || echo /etc/ssl/cert.pem)"
  "$PYTHON_BIN" "$ROOT_DIR/server.py" --port "$PORT" &
  SERVER_PID=$!
  READY=0
  for _ in $(seq 1 40); do
    if verify_health; then
      READY=1
      break
    fi
    if ! kill -0 "$SERVER_PID" 2>/dev/null; then
      break
    fi
    sleep 0.15
  done
  if [[ "$READY" != "1" ]]; then
    echo "[honeycomb] Error: server on port ${PORT} did not become ready with the requested capabilities (${HEALTH_ERR:-startup timeout})." >&2
    echo "[honeycomb] Check the server output above, or pick a fresh unused port (--port N)." >&2
    if kill -0 "$SERVER_PID" 2>/dev/null; then
      kill "$SERVER_PID" 2>/dev/null || true
    fi
    SERVER_PID=""
    exit 1
  fi
else
  # Reusing an existing server is only safe when it reports the requested
  # capabilities and a verifiable instance identity; never silently proceed.
  if ! verify_health; then
    echo "[honeycomb] Error: server already listening on port ${PORT} cannot be reused: ${HEALTH_ERR}." >&2
    echo "[honeycomb] It may be an older server or running with different flags. Pick a fresh unused port, e.g. --port $((PORT + 1))." >&2
    exit 1
  fi
fi

# Only persist the port after the server passed verification.
# Remember the chosen port so a Finder / Dock launch of Honeycomb Lens.app
# reconnects to the same flagged server instead of falling back to 8765.
defaults write com.honeycomb.lens HONEYCOMB_PORT -string "$PORT" 2>/dev/null || true
defaults write com.honeycomb.lens HONEYCOMB_INSTANCE_ID -string "$INSTANCE_ID" 2>/dev/null || true

echo "[honeycomb] Launching Honeycomb Lens transparent desktop overlay..."
echo "  Health: http://127.0.0.1:${PORT}/api/health"
echo "  Instance: ${INSTANCE_ID}"
echo "  Shortcuts: ⌘⇧L Circle to explain | ⌘⇧H Explain screen | ⌘⇧P Draw | ⌘⇧A Guided tour | ⌘⇧X Clear all"
OPEN_ARGS=(-n -W --env "HONEYCOMB_PORT=$PORT" --env "HONEYCOMB_INSTANCE_ID=$INSTANCE_ID")
[[ -n "${HONEYCOMB_SCREEN:-}" ]] && OPEN_ARGS+=(--env "HONEYCOMB_SCREEN=$HONEYCOMB_SCREEN")
[[ -n "${HONEYCOMB_AUTOSCAN:-}" ]] && OPEN_ARGS+=(--env "HONEYCOMB_AUTOSCAN=$HONEYCOMB_AUTOSCAN")
[[ -n "${HONEYCOMB_EDITORIAL:-}" ]] && OPEN_ARGS+=(--env "HONEYCOMB_EDITORIAL=$HONEYCOMB_EDITORIAL")
open "${OPEN_ARGS[@]}" "$APP"
