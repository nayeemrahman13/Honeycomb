#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
SWIFT_SRC="$ROOT_DIR/macos/HoneycombOverlay.swift"
BIN="$ROOT_DIR/macos/HoneycombOverlay"
PORT="${HONEYCOMB_PORT:-8765}"
SERVER_PID=""

cleanup() {
  if [[ -n "$SERVER_PID" ]]; then
    kill "$SERVER_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

if [[ ! -x "$BIN" || "$SWIFT_SRC" -nt "$BIN" ]]; then
  echo "[honeycomb] Compiling native macOS Swift 6 overlay..."
  swiftc -O -parse-as-library "$SWIFT_SRC" -o "$BIN" \
    -framework AppKit \
    -framework WebKit \
    -framework ScreenCaptureKit \
    -framework Vision \
    -framework Carbon \
    -framework UniformTypeIdentifiers
  echo "[honeycomb] Built $BIN"
fi

if ! curl -sf "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
  echo "[honeycomb] Starting Fireworks Nexus swarm server on 127.0.0.1:${PORT}..."
  python3 "$ROOT_DIR/server.py" --port "$PORT" &
  SERVER_PID=$!
  for _ in $(seq 1 40); do
    if curl -sf "http://127.0.0.1:${PORT}/api/health" >/dev/null 2>&1; then
      break
    fi
    sleep 0.15
  done
fi

echo "[honeycomb] Launching Honeycomb Lens transparent desktop overlay..."
echo "  Hotkeys: ⌘⇧H Swarm Scan | ⌘⇧A Autopilot Tour | ⌘⇧L Circle to Explain | ⌘⇧P Paint Ink | ⌘⇧X Clear"
"$BIN"
