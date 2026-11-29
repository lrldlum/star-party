#!/bin/bash
# Build the unsigned Star Party Host.app on Justin's M1.
# Creates a fresh Python 3.12 arm64 venv, installs the pinned wheels
# (including mlx==0.32.5), runs PyInstaller, trims the bundle, writes
# build_info.json with mac_signing=unsigned, and smoke-tests the app.
# Does not sign, notarize, or change system settings.
set +x
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]; then
  echo "build_local.sh runs on an Apple silicon Mac (arm64)." >&2
  exit 2
fi

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"

pick_python() {
  local candidate
  for candidate in \
    python3.12 \
    /opt/homebrew/bin/python3.12 \
    /usr/local/bin/python3.12 \
    /Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12
  do
    if ! command -v "$candidate" >/dev/null 2>&1 && [ ! -x "$candidate" ]; then
      continue
    fi
    if "$candidate" -c 'import platform,sys; raise SystemExit(0 if sys.version_info[:2]==(3,12) and platform.machine()=="arm64" else 1)'; then
      printf '%s\n' "$candidate"
      return 0
    fi
  done
  return 1
}

PY=$(pick_python) || {
  echo "Python 3.12 arm64 was not found." >&2
  echo "Install it from python.org or Homebrew: brew install python@3.12" >&2
  exit 2
}
echo "Using $($PY -c 'import sys; print(sys.executable, sys.version.split()[0])')"

VENV="$ROOT/packaging/mac/.venv"
rm -rf "$VENV"
"$PY" -m venv "$VENV"
"$VENV/bin/python" -m pip install --upgrade pip
"$VENV/bin/python" -m pip install -r packaging/mac/requirements-mac.txt 'pyinstaller==6.22.3'

OUT=${STARPARTY_OUT:-$ROOT/packaging/mac/out}
mkdir -p "$OUT"
export STARPARTY_OUT="$OUT"
export PATH="$VENV/bin:$PATH"
bash packaging/mac/build_app.sh

APP="$OUT/Star Party Host.app"
if [ ! -d "$APP" ]; then
  echo "The .app was not written to $OUT" >&2
  exit 1
fi

SMOKE_HOME=$(mktemp -d)
cleanup() {
  rm -rf "$SMOKE_HOME"
}
trap cleanup EXIT
"$VENV/bin/python" packaging/mac/smoke_test.py --app "$APP" --home "$SMOKE_HOME" --allow-metal

ZIP=$(find "$OUT" -maxdepth 1 -name 'StarPartyHost-mac-*.zip' -type f -print | head -n 1)
echo "Unsigned build is ready."
echo "app=$APP"
if [ -n "$ZIP" ]; then
  echo "zip=$ZIP"
fi
echo "mac_signing=unsigned"
echo "Sign it with: bash packaging/mac/sign_notarize_local.sh \"$APP\""
echo "Guide: docs/MAC_LOCAL_BUILD.md"
