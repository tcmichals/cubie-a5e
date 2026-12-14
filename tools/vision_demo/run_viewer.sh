#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_PY="${SCRIPT_DIR}/.venv/bin/python"
if [ ! -x "${VENV_PY}" ]; then
    echo "ERROR: ${VENV_PY} not found. Run: uv venv ${SCRIPT_DIR}/.venv && uv pip install --python ${VENV_PY} -r ${SCRIPT_DIR}/requirements.txt" >&2
    exit 1
fi
exec "${VENV_PY}" "${SCRIPT_DIR}/pc_viewer.py" "$@"
