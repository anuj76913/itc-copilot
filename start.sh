#!/usr/bin/env sh
# ITC Copilot: start the app locally on macOS / Linux (backend :8000, frontend :5173).
#   ./start.sh          (Ctrl+C stops both servers)
# Needs: uv (https://docs.astral.sh/uv/) and Node.js 22+. Uses SQLite; AI is off unless you
# put a Groq key in .env.
set -eu
ROOT="$(cd "$(dirname "$0")" && pwd)"

need() {
  command -v "$1" >/dev/null 2>&1 || { echo "Missing: $1. $2" >&2; exit 1; }
}
need uv "Install it: curl -LsSf https://astral.sh/uv/install.sh | sh"
need npm "Install Node.js 22 or later from https://nodejs.org"

[ -f "$ROOT/.env" ] || { cp "$ROOT/.env.example" "$ROOT/.env"; echo "Created .env from .env.example (local settings, AI off)."; }

echo "Preparing the backend (Python packages, database)..."
(cd "$ROOT/backend" && uv sync && uv run alembic upgrade head)
echo "Preparing the frontend (npm packages)..."
(cd "$ROOT/frontend" && { [ -d node_modules ] || npm ci; })

(cd "$ROOT/backend" && uv run uvicorn app.main:app --port 8000) &
BACKEND=$!
(cd "$ROOT/frontend" && npm run dev -- --port 5173 --strictPort) &
FRONTEND=$!
trap 'kill $BACKEND $FRONTEND 2>/dev/null' INT TERM EXIT

i=0
until curl -fs http://localhost:5173/api/health >/dev/null 2>&1; do
  i=$((i + 1)); [ "$i" -gt 60 ] && { echo "The servers did not start within a minute." >&2; exit 1; }
  sleep 1
done
echo "ITC Copilot is running: http://localhost:5173  (Ctrl+C to stop)"
if command -v open >/dev/null 2>&1; then
  open http://localhost:5173 || true
elif command -v xdg-open >/dev/null 2>&1; then
  xdg-open http://localhost:5173 >/dev/null 2>&1 || true
fi
wait
