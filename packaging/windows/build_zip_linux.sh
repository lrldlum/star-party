#!/bin/bash
# Build the portable Windows zip on Linux. No PyInstaller and no Windows runner.
# Writes dist-win/StarPartyHost-<version>-win64.zip, a .sha256 file, and build_info.json.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"
export PYTHONPATH="${ROOT}${PYTHONPATH:+:${PYTHONPATH}}"
exec python3 "${ROOT}/packaging/windows/linux_build.py" "$@"
