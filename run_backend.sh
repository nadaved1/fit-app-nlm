#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")" && pwd)"
export PYTHONPATH="${ROOT_DIR}/../hailo-apps:${PYTHONPATH:-}"

# Source hailo-apps environment (sets TAPPAS_POST_PROC_DIR, etc.)
if [ -f "${ROOT_DIR}/../hailo-apps/setup_env.sh" ]; then
	pushd "${ROOT_DIR}/../hailo-apps" >/dev/null
	set +u
	source ./setup_env.sh
	set -u
	popd >/dev/null
fi

# Prefer the hailo-apps venv python, fall back to system python3
if [ -x "${ROOT_DIR}/../hailo-apps/venv_hailo_apps/bin/python" ]; then
	BACKEND_PYTHON="${ROOT_DIR}/../hailo-apps/venv_hailo_apps/bin/python"
else
	BACKEND_PYTHON="python3"
fi

cd "${ROOT_DIR}/backend"
echo "Starting Fit-App NLM backend on http://0.0.0.0:8000 ..."
"${BACKEND_PYTHON}" -m uvicorn main:app --host 0.0.0.0 --port 8000
