#!/usr/bin/env bash
# Starts engine (SIMULATION, paced to real time) + control service. Dashboard: cd dashboard && npm run dev
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
SOCK="${ANC_SOCK:-/tmp/anc}"
[ -x "$ROOT/anc-engine/build/anc_engine" ] || (cd "$ROOT/anc-engine" && cmake -S . -B build && cmake --build build -j)
"$ROOT/anc-engine/build/anc_engine" --serve "$SOCK" --realtime-sim --limit 1 "$@" &
ENGINE=$!
trap 'kill $ENGINE 2>/dev/null || true' EXIT
sleep 1
cd "$ROOT/control-service" && uv run python -m anc_service --engine-dir "$SOCK" --data "$ROOT/data" --port 8000
