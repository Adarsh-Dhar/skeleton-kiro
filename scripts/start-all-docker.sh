#!/bin/bash
# Start / stop F1 SETUP LAB (Docker, with Speed Dreams) and WATTWISE LAB (native) together.
# Usage: scripts/start-all-docker.sh [start|stop|status|check]      (start = default; Ctrl+C stops both)
# Env:   F1_PORT, WATTWISE_PORT
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
F1_DOCKER="$SCRIPT_DIR/start-f1-docker.sh"
WW="$SCRIPT_DIR/start-wattwise.sh"
cmd="${1:-start}"

case "$cmd" in
    stop)
        "$F1_DOCKER" stop
        "$WW" stop
        exit 0
        ;;
    status)
        rc=0
        "$F1_DOCKER" status || rc=1
        "$WW" status || rc=1
        exit $rc
        ;;
    check)
        "$F1_DOCKER" check && "$WW" check
        exit $?
        ;;
    start)
        ;;
    *)
        echo "error: unknown command '$cmd' (use start, stop, status or check)" >&2
        exit 1
        ;;
esac

echo "Starting F1 SETUP LAB (Docker, http://127.0.0.1:${F1_PORT:-8001}) and WATTWISE LAB (http://127.0.0.1:${WATTWISE_PORT:-8002}) ..."
echo "F1 uses Docker with Speed Dreams; WATTWISE runs natively. Press Ctrl+C to stop both."

# Start F1 in Docker (returns once the container is up)
"$F1_DOCKER" start || exit 1

# Start WATTWISE in the background so we can trap Ctrl+C
"$WW" start </dev/null 2>&1 | sed -l 's/^/[wattwise] /' &
ww_pid=$!

stopping=0
shutdown() {
    [[ $stopping -eq 1 ]] && return
    stopping=1
    echo
    echo "Stopping both applications ..."
    "$F1_DOCKER" stop >/dev/null 2>&1
    "$WW" stop >/dev/null 2>&1
    kill -TERM "$ww_pid" 2>/dev/null || true
}
trap shutdown INT TERM

# Wait for WATTWISE; if it exits, stop F1 too
while kill -0 "$ww_pid" 2>/dev/null; do
    sleep 1
done
shutdown
wait 2>/dev/null
echo "Both applications stopped."
