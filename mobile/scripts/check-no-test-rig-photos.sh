#!/usr/bin/env bash
# BLOCKER wrapper: unlicensed ZWO/Sky-Watcher test rig photos must not ship publicly.
set -euo pipefail
cd "$(dirname "$0")/.."
exec node tools/check-no-test-rig-photos.mjs "$@"
