#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
SWIFT_SRC="$ROOT_DIR/macos/HoneycombOverlay.swift"
# A real .app bundle gives macOS a stable TCC identity (bundle id + signature)
# and its own "responsible process", so Screen Recording / Accessibility /
# Input Monitoring grants stick to Lens instead of to the terminal.
APP="$ROOT_DIR/macos/HoneycombLens.app"
PLIST="$APP/Contents/Info.plist"
BIN="$APP/Contents/MacOS/HoneycombLens"
PORT="${HONEYCOMB_PORT:-8765}"
SERVER_PID=""

usage() {
  cat <<'EOF'
Usage: ./launch_overlay.sh [options]

Launches the Honeycomb Lens native macOS overlay and (when no healthy server is
already listening on the port) the local Fireworks Nexus swarm server.

Options:
  --port N          Server port (default: $HONEYCOMB_PORT or 8765)
  --simple-dock     Enable the simplified Lens dock (HONEYCOMB_SIMPLE_DOCK=1)
  --canvas          Enable the negotiated Intelligent Canvas path (HONEYCOMB_CANVAS=1)
  --offline-canvas  Plan canvas scenes locally without a model call (HONEYCOMB_CANVAS_OFFLINE=1)
  -h, --help        Show this help

Environment variables (equivalent to the flags):
  HONEYCOMB_PORT, HONEYCOMB_SIMPLE_DOCK=1, HONEYCOMB_CANVAS=1,
  HONEYCOMB_CANVAS_OFFLINE=1

Rollout notes:
  - The launcher reuses any healthy server already on the chosen port, which can
    hide changes to environment flags. Use a fresh, unused port for each
    interactive run, e.g.:
      HONEYCOMB_PORT=8876 HONEYCOMB_SIMPLE_DOCK=1 HONEYCOMB_CANVAS=1 ./launch_overlay.sh
  - Check capabilities at http://127.0.0.1:<port>/api/health
    ("simple_dock": true, "canvas_v1": true appear only when enabled).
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
    --simple-dock)
      export HONEYCOMB_SIMPLE_DOCK=1
      shift
      ;;
    --canvas)
      export HONEYCOMB_CANVAS=1
      shift
      ;;
    --offline-canvas)
      export HONEYCOMB_CANVAS_OFFLINE=1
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

# Remember the chosen port so a Finder / Dock launch of Honeycomb Lens.app
# reconnects to the same flagged server instead of falling back to 8765.
defaults write com.honeycomb.lens HONEYCOMB_PORT -string "$PORT" 2>/dev/null || true

# The server intentionally outlives the overlay window so the app can be
# reopened from Finder or the Dock and still reach it. Stop it with:
#   lsof -ti tcp:$PORT | xargs kill
cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    echo "[honeycomb] Server still running on http://127.0.0.1:${PORT} (lsof -ti tcp:${PORT} | xargs kill to stop)."
  fi
}
trap cleanup EXIT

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
if ! curl -sf "$HEALTH_URL" >/dev/null 2>&1; then
  echo "[honeycomb] Starting Fireworks Nexus swarm server on 127.0.0.1:${PORT}..."
  python3_bin="${PYTHON:-python3}"
  # Python.org installs ship without CA certs; point at certifi so HTTPS works.
  export SSL_CERT_FILE="$("$python3_bin" -c 'import certifi; print(certifi.where())' 2>/dev/null || echo /etc/ssl/cert.pem)"
  "$python3_bin" "$ROOT_DIR/server.py" --port "$PORT" &
  SERVER_PID=$!
  for _ in $(seq 1 40); do
    if curl -sf "$HEALTH_URL" >/dev/null 2>&1; then
      break
    fi
    sleep 0.15
  done
else
  # Reusing an existing server can hide flag changes; surface a mismatch.
  if [[ "${HONEYCOMB_SIMPLE_DOCK:-}" == "1" ]] && ! curl -sf "$HEALTH_URL" | grep -q '"simple_dock"'; then
    echo "[honeycomb] Warning: server on port ${PORT} is already running without simple_dock; use a fresh unused port to test it." >&2
  fi
  if [[ "${HONEYCOMB_CANVAS:-}" == "1" ]] && ! curl -sf "$HEALTH_URL" | grep -q '"canvas_v1"'; then
    echo "[honeycomb] Warning: server on port ${PORT} is already running without canvas_v1; use a fresh unused port to test it." >&2
  fi
fi

echo "[honeycomb] Launching Honeycomb Lens transparent desktop overlay..."
echo "  Health: http://127.0.0.1:${PORT}/api/health"
echo "  Shortcuts: ⌘⇧L Circle to explain | ⌘⇧H Explain screen | ⌘⇧P Draw | ⌘⇧A Guided tour | ⌘⇧X Clear all"
OPEN_ARGS=(-n -W --env "HONEYCOMB_PORT=$PORT")
[[ -n "${HONEYCOMB_SCREEN:-}" ]] && OPEN_ARGS+=(--env "HONEYCOMB_SCREEN=$HONEYCOMB_SCREEN")
[[ -n "${HONEYCOMB_AUTOSCAN:-}" ]] && OPEN_ARGS+=(--env "HONEYCOMB_AUTOSCAN=$HONEYCOMB_AUTOSCAN")
open "${OPEN_ARGS[@]}" "$APP"
