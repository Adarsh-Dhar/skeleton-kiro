#!/bin/bash
# Start / stop / inspect F1 SETUP LAB in Docker (Linux container with Speed Dreams).
# Use this on macOS/Windows where Speed Dreams is not available natively.
# Usage: scripts/start-f1-docker.sh [start|stop|status|logs|check]
# Env:   F1_PORT (host port, default 8001), DOCKER_COMPOSE_FILES (override compose files)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
COMPOSE_DIR="$ROOT/f1-setup-lab/docker"
COMPOSE_FILES=(-f "$COMPOSE_DIR/docker-compose.yml")

# Local development uses the repository's data/trialforge.db via bind mount.
if [[ -f "$COMPOSE_DIR/docker-compose.override.yml" ]]; then
    COMPOSE_FILES+=(-f "$COMPOSE_DIR/docker-compose.override.yml")
fi

cmd="${1:-start}"
port="${F1_PORT:-8001}"

case "$cmd" in
    start)
        command -v docker >/dev/null 2>&1 || { echo "error: docker not found" >&2; exit 1; }
        docker info >/dev/null 2>&1 || { echo "error: Docker daemon is not running. Start Docker Desktop first." >&2; exit 1; }
        echo "Building and starting F1 SETUP LAB in Docker (http://127.0.0.1:$port) ..."
        docker compose "${COMPOSE_FILES[@]}" up -d --build
        # The emulated amd64 container can take a while to reach "running"; wait for it so a
        # follow-up `logs` does not hit a not-yet-created container.
        for _ in $(seq 1 90); do
            state="$(docker inspect -f '{{.State.Status}}' f1-setup-lab 2>/dev/null || true)"
            [[ "$state" == "running" ]] && break
            sleep 2
        done
        echo "F1 SETUP LAB is starting. First run installs Speed Dreams from Flathub (may take several minutes)."
        echo "Check logs with: scripts/start-f1-docker.sh logs"
        ;;
    stop)
        docker compose "${COMPOSE_FILES[@]}" down
        ;;
    status)
        docker compose "${COMPOSE_FILES[@]}" ps
        ;;
    logs)
        # Right after `start` the container can still be recreating (the emulated amd64 image
        # takes a while to come up); `logs -f` then fails with "No such container". Retry briefly.
        for _ in 1 2 3 4 5 6 7 8 9 10; do
            docker compose "${COMPOSE_FILES[@]}" logs -f && exit 0
            sleep 2
        done
        exit 1
        ;;
    check)
        command -v docker >/dev/null 2>&1 || { echo "error: docker not found" >&2; exit 1; }
        docker info >/dev/null 2>&1 || { echo "error: Docker daemon is not running" >&2; exit 1; }
        echo "docker: OK"
        echo "compose files:"
        printf '  %s\n' "${COMPOSE_FILES[@]}"
        ;;
    *)
        echo "error: unknown command '$cmd' (use start, stop, status, logs or check)" >&2
        exit 1
        ;;
esac
