#!/usr/bin/env bash
# Run the whole app without Docker, in this one terminal. Ctrl+C stops every service.
#
#   ./dev.sh
#
# Reads .env like docker compose does (variables already set in your shell win), and points
# DATABASE_URL at the local PostgreSQL instead of Docker's "db" host. Each service runs from
# its own folder with its own .venv and the same PYTHONPATH its Dockerfile sets.

cd "$(dirname "$0")" || exit 1

if [ -f .env ]; then
  while IFS='=' read -r key value || [ -n "$key" ]; do
    [[ $key =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    [ -n "${!key+x}" ] && continue
    value=${value%$'\r'}; value=${value%\"}; value=${value#\"}
    export "$key=$value"
  done < .env
fi
export DATABASE_URL="${DATABASE_URL:-postgresql://solar:solar@localhost:5432/solar_line}"
export DATABASE_URL="${DATABASE_URL/@db:/@localhost:}"
export PYTHONUNBUFFERED=1

for dir in simulator collector analytics rag erp api; do
  if [ ! -x "backend/$dir/.venv/bin/python" ]; then
    echo "backend/$dir has no .venv. Set it up first (README: Run it → Without Docker)."; exit 1
  fi
done
[ -d frontend/node_modules ] || { echo "Run 'cd frontend && npm install' first."; exit 1; }

# start NAME FOLDER PYTHONPATH COMMAND...: run in the background, every output line prefixed with NAME.
start() {
  local name=$1 dir=$2 path=$3; shift 3
  (cd "$dir" && PYTHONPATH=$path exec "$@" 2>&1) | awk -v p="$(printf '%-10s|' "$name")" '{ print p, $0; fflush() }' &
}

trap 'trap - INT TERM EXIT; kill 0' INT TERM EXIT

echo "Loading documents..."
(cd backend/rag && .venv/bin/python -m rag.ingest) || exit 1

start simulator backend/simulator ""                                    .venv/bin/python -m sim.server --speed "${SIM_SPEED:-10}"
start erp       backend/erp       ""                                    .venv/bin/python -m uvicorn --factory erp.mock:app --port 8100
sleep 2  # let both start listening before their clients connect
start collector backend/collector ../simulator                          .venv/bin/python -m collector.main
start analytics backend/analytics ../simulator                          .venv/bin/python -m analytics.main
start erp-sync  backend/erp       ""                                    .venv/bin/python -m erp.sync
start api       backend/api       ../analytics:../simulator:../rag      .venv/bin/python -m uvicorn app.main:app --port 8000
start web       frontend          ""                                    npm run dev

echo "Starting. Open http://localhost:5173 (API docs: http://localhost:8000/docs). Ctrl+C stops everything."
wait
