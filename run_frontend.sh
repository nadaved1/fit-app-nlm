#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "${ROOT_DIR}/frontend"

# Install node modules if missing
if [ ! -d "node_modules" ]; then
	echo "Installing frontend dependencies..."
	npm install
fi

echo "Starting Fit-App NLM frontend on http://0.0.0.0:5173 ..."
npm run dev -- --host 0.0.0.0 --port 5173
