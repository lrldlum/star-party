#!/bin/bash
# Portable fallback for when the .app cannot start. Arm64 Python 3.12, no admin.
# Does not change the firewall, launch agents, or other system settings.
set +x
set -euo pipefail
cd "$(dirname "$0")"

arch=$(uname -m)
if [ "$arch" != "arm64" ]; then
  echo "This build is for an Apple silicon Mac (arm64). This Mac reports $arch."
  exit 1
fi

py=""
for candidate in python3.12 python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    ver=$("$candidate" -c 'import sys; print("%d.%d" % sys.version_info[:2])')
    mach=$("$candidate" -c 'import platform; print(platform.machine())')
    if [ "$ver" = "3.12" ] && [ "$mach" = "arm64" ]; then
      py=$(command -v "$candidate")
      break
    fi
  fi
done

if [ -z "$py" ]; then
  echo "Python 3.12 for Apple silicon was not found."
  echo "Install the universal2 macOS package from https://www.python.org/downloads/macos/"
  echo "Then run setup.command again. It does not ask for an admin password."
  exit 1
fi

"$py" -m venv venv
./venv/bin/python -m pip install --upgrade pip
./venv/bin/python -m pip install -r requirements-mac.txt
mkdir -p bin
./venv/bin/python ./fetch_cloudflared.py --dest "$PWD/bin/cloudflared"
echo "Setup finished. Double-click start_host.command."
