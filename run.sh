#!/bin/sh
set -eu

root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$root"

mode=${1:-live}
preview_api_port=${CALLSAATHI_PORT:-8001}
preview_web_port=${CALLSAATHI_FRONTEND_PORT:-3001}
case "$mode:$#" in
    demo:1) default_api=8001; default_web=3001 ;;
    live:0|live:1|live-preview:1)
        if [ ! -f .env ]; then
            printf 'Live mode needs a private .env. See README.md.\n' >&2
            exit 1
        fi
        set -a
        . ./.env
        set +a
        default_api=8000; default_web=3000
        ;;
    *) printf 'Usage: %s [demo|live|live-preview]\n' "$0" >&2; exit 2 ;;
esac

python_command=${PYTHON:-python3}
if [ "$mode" = live ]; then
    api_port=${CALLSAATHI_PORT:-${CALLSAATHI_API_PORT:-$default_api}}
    web_port=${CALLSAATHI_FRONTEND_PORT:-$default_web}
elif [ "$mode" = live-preview ]; then
    api_port=$preview_api_port
    web_port=$preview_web_port
else
    api_port=${CALLSAATHI_PORT:-$default_api}
    web_port=${CALLSAATHI_FRONTEND_PORT:-$default_web}
fi
state="$PWD/data"

for command in "$python_command" node npm curl; do
    command -v "$command" >/dev/null 2>&1 || {
        printf 'Required command not found: %s\n' "$command" >&2
        exit 1
    }
done

"$python_command" - "$api_port" "$web_port" <<'PY'
import socket
import sys

try:
    ports = [int(value) for value in sys.argv[1:]]
    if len(set(ports)) != 2 or any(not 1024 <= port <= 65535 for port in ports):
        raise ValueError
except ValueError:
    sys.exit('Use two distinct port numbers between 1024 and 65535.')
for port in ports:
    with socket.socket() as check:
        try:
            check.bind(('127.0.0.1', port))
        except OSError:
            sys.exit(f'Port {port} is busy. Choose another with CALLSAATHI_PORT or CALLSAATHI_FRONTEND_PORT.')
PY

mkdir -p "$state"
if [ ! -x .venv/bin/python ]; then
    "$python_command" -m venv .venv
    rm -f "$state/demo-requirements.txt"
fi
if ! cmp -s requirements.txt "$state/demo-requirements.txt"; then
    .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
    cp requirements.txt "$state/demo-requirements.txt"
fi
if [ ! -x frontend/node_modules/.bin/vite ] ||
    ! cmp -s frontend/package-lock.json "$state/demo-package-lock.json"; then
    (cd frontend && ONNXRUNTIME_NODE_INSTALL_CUDA=skip npm ci)
    cp frontend/package-lock.json "$state/demo-package-lock.json"
fi

export VITE_API_BASE_URL=
export CALLSAATHI_MODE="$mode"
app_target=api:app
set --
if [ "$mode" = live-preview ]; then
    export CALLSAATHI_MODE=live CALLSAATHI_TELEPHONY=simulated CALLSAATHI_SEED_DEMO=1
    app_target=api:create_local_visit_app
    set -- --factory --no-proxy-headers
elif [ "$mode" = demo ]; then
    unset GROQ_API_KEY GEMINI_API_KEY LLM_API_KEY
    export CALLSAATHI_SEED_DEMO=1 CALLSAATHI_OWNER_TOKEN=callsaathi-local-demo
    export CALLSAATHI_DB_PATH="$state/demo.sqlite3"
else
    export CALLSAATHI_SEED_DEMO=0
    export CALLSAATHI_DB_PATH="${CALLSAATHI_DB_PATH:-$state/live.sqlite3}"
fi
export CALLSAATHI_API_TARGET="http://127.0.0.1:$api_port"
(cd frontend && npm run build)

api_pid=
web_pid=
cleanup() {
    for pid in "$web_pid" "$api_pid"; do
        if [ -n "$pid" ]; then
            kill "$pid" 2>/dev/null || :
            wait "$pid" 2>/dev/null || :
        fi
    done
}
trap cleanup EXIT
trap 'exit 0' INT TERM

wait_for_health() {
    url=$1
    pid=$2
    attempt=0
    while ! curl --noproxy '*' -fsS --max-time 1 "$url" >/dev/null 2>&1; do
        if ! kill -0 "$pid" 2>/dev/null || [ "$attempt" -ge 20 ]; then
            printf 'Could not start CallSaathi at %s. See the server output above.\n' "$url" >&2
            exit 1
        fi
        attempt=$((attempt + 1))
        sleep 1
    done
}

.venv/bin/python -B -m uvicorn "$app_target" "$@" --host 127.0.0.1 --port "$api_port" --workers 1 &
api_pid=$!
wait_for_health "$CALLSAATHI_API_TARGET/api/health" "$api_pid"

(cd frontend && exec node node_modules/vite/bin/vite.js preview --port "$web_port" --strictPort) &
web_pid=$!
wait_for_health "http://127.0.0.1:$web_port/api/health" "$web_pid"
printf '\nCallSaathi %s ready at http://127.0.0.1:%s\nPress Ctrl+C to stop both services.\n' "$mode" "$web_port"

while kill -0 "$api_pid" 2>/dev/null && kill -0 "$web_pid" 2>/dev/null; do
    sleep 1
done
printf 'A CallSaathi service stopped. See the server output above.\n' >&2
exit 1
