#!/usr/bin/env bash
# Safe replacement: installs dependencies without overwriting source files.
set -euo pipefail
exec bash "$(dirname "$0")/scripts/setup.sh" "$@"
