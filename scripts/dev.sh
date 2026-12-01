#!/usr/bin/env bash
# Run the whole demo locally: AI gateway (LiteLLM :4000) + claims app (:8080).
# Usage: DEMO_PROFILE=<profile> scripts/dev.sh up | down | status | logs
# Config comes from config/profiles/<profile>.toml, secrets from your OS keychain
# (see scripts/configure.py). No .env file; secrets only live in the child processes' environment.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUN="$ROOT/.run"; mkdir -p "$RUN"
: "${DEMO_PROFILE:?Set DEMO_PROFILE, e.g. DEMO_PROFILE=my-profile scripts/dev.sh up}"
export DEMO_PROFILE

start_gateway() {
  ( cd "$ROOT"
    eval "$(uv run --no-sync python -m scripts.env_export)"
    export CHAOS_FILE="$ROOT/.chaos"
    cd src/gateway
    nohup .venv/bin/litellm --config config.yaml --host 127.0.0.1 --port 4000 >"$RUN/gateway.log" 2>&1 &
    echo $! >"$RUN/gateway.pid" )
}
start_app() {
  ( cd "$ROOT"
    OTEL_SERVICE_NAME=claims-app nohup uv run --no-sync uvicorn src.app.main:app --host 127.0.0.1 --port 8080 >"$RUN/app.log" 2>&1 &
    echo $! >"$RUN/app.pid" )
}
wait_for() { for _ in $(seq 1 60); do curl -fsS "$1" >/dev/null 2>&1 && return 0; sleep 1; done; echo "timeout: $1"; return 1; }

case "${1:-up}" in
  up)   start_gateway; start_app
        wait_for http://127.0.0.1:4000/health/liveliness && wait_for http://127.0.0.1:8080/healthz
        echo "gateway :4000 and app :8080 up (profile: $DEMO_PROFILE) -> http://127.0.0.1:8080" ;;
  down) for p in gateway app; do [[ -f "$RUN/$p.pid" ]] && kill "$(cat "$RUN/$p.pid")" 2>/dev/null || true; rm -f "$RUN/$p.pid"; done
        pkill -f "litellm --config config.yaml" 2>/dev/null || true; pkill -f "uvicorn src.app.main:app" 2>/dev/null || true; echo down ;;
  status) curl -fsS http://127.0.0.1:4000/health/liveliness >/dev/null && echo "gateway ok" || echo "gateway down"
          curl -fsS http://127.0.0.1:8080/healthz >/dev/null && echo "app ok" || echo "app down" ;;
  logs) tail -n 50 "$RUN/gateway.log" "$RUN/app.log" ;;
esac
