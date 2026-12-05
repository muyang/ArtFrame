#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
NODE_DIR="$(python3 -c 'from scripts.dev import node_binary; from pathlib import Path; print(Path(node_binary()).parent)')"
export PATH="$NODE_DIR:$PATH"
export NEXT_TELEMETRY_DISABLED=1
mkdir -p .runtime
if [ ! -x apps/api/.venv/bin/python ]; then
  python3 -m venv apps/api/.venv
fi
apps/api/.venv/bin/python -m pip install --disable-pip-version-check -r apps/api/requirements-dev.txt -r apps/device-agent/requirements.txt
npm --prefix apps/web ci --cache "$PWD/.runtime/npm-cache"
npm --prefix apps/web run build
printf '\nReady. Start with: python3 scripts/dev.py\n'
