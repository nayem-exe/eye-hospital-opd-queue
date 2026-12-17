#!/usr/bin/env bash
set -euo pipefail

# Start both FastAPI (via uv) and Vite React dev server concurrently.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

if [ ! -f "${ROOT_DIR}/backend/.env" ]; then
  cp "${ROOT_DIR}/backend/.env.example" "${ROOT_DIR}/backend/.env"
  echo "Created backend/.env from .env.example"
fi

cleanup() {
  echo ""
  echo "Stopping servers..."
  kill 0 2>/dev/null || true
}
trap cleanup EXIT INT TERM

echo "Starting FastAPI backend on http://127.0.0.1:8000 ..."
(
  cd "${ROOT_DIR}/backend"
  uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
) &

echo "Starting React frontend on http://127.0.0.1:5173 ..."
(
  cd "${ROOT_DIR}/frontend"
  npm run dev
) &

wait
