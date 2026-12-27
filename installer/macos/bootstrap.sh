#!/bin/bash
# Star Party macOS web-installer / launcher for Apple Silicon.
# Downloads latest.json, verifies SHA-256, installs Star Party.app, then launches it.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
SETUP="$ROOT/installer/websetup.py"
if [ ! -f "$SETUP" ]; then
  # When packaged inside Star Party Setup.app, websetup.py sits in Resources.
  if [ -f "$HERE/websetup.py" ]; then
    SETUP="$HERE/websetup.py"
  elif [ -f "$HERE/../Resources/websetup.py" ]; then
    SETUP="$HERE/../Resources/websetup.py"
  fi
fi

PYTHON=""
for candidate in python3 /usr/bin/python3 /opt/homebrew/bin/python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
if [ -z "$PYTHON" ]; then
  echo "Python 3 is required to run the Star Party web-installer." >&2
  exit 1
fi

PLATFORM="${STARPARTY_PLATFORM_ID:-macos-arm64}"
exec "$PYTHON" "$SETUP" --platform "$PLATFORM" "$@"
