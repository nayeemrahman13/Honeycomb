#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/../.."
unset HONEYCOMB_CANVAS_OFFLINE
exec ./launch_lens.sh --modal --simple-dock --canvas-v2 --port "${HONEYCOMB_PORT:-8878}"
