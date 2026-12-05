#!/usr/bin/env bash
# Start the API (port 8000) and the web app (port 3000) for local development.
set -euo pipefail
cd "$(dirname "$0")"
( cd api && python3 -m uvicorn app.main:app --reload --port 8000 ) &
API_PID=$!
trap 'kill $API_PID 2>/dev/null' EXIT
cd web && npm run dev
