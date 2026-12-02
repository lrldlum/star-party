#!/bin/bash
# Build StarPartySetup.exe on Linux. The Python/CUDA runtime is not inside it.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
cd "$HERE"

if [ ! -f starparty.ico ]; then
  echo "starparty.ico is missing" >&2
  exit 1
fi

OVERLAY="$HERE/overlay"
rm -rf "$OVERLAY"
mkdir -p "$OVERLAY/app/host/core" \
  "$OVERLAY/app/backend/app" \
  "$OVERLAY/app/backend/app/static/webapp/_expo/static/js/web"
cp "$ROOT/host/core/app.py" "$OVERLAY/app/host/core/app.py"
cp "$ROOT/backend/app/webapp.py" "$OVERLAY/app/backend/app/webapp.py"
cp "$ROOT/backend/app/party_logic.py" "$OVERLAY/app/backend/app/party_logic.py"
cp "$ROOT/backend/app/static/webapp/_expo/static/js/web/[id]-e5fc179a47aabd4d121f6576a0458322.js" \
  "$OVERLAY/app/backend/app/static/webapp/_expo/static/js/web/[id]-e5fc179a47aabd4d121f6576a0458322.js"

if [ ! -d node_modules/electron ]; then
  npm install --no-audit --no-fund
fi
rm -rf win-unpacked-stage win-unpacked
# No --icon / win32metadata: those need Wine. The window and the shortcuts use starparty.ico directly.
npx electron-packager . StarParty \
  --platform=win32 \
  --arch=x64 \
  --out=win-unpacked-stage \
  --overwrite \
  --asar=false \
  --executable-name=StarParty \
  --ignore=node_modules \
  --ignore=win-unpacked \
  --ignore=StarPartySetup \
  --ignore='\.exe$' \
  --ignore=shot_ \
  --ignore=shot\\.js \
  --ignore=installer\\.nsi \
  --ignore=build_installer \
  --ignore=runtime\\.test\\.js
mv win-unpacked-stage/StarParty-win32-x64 win-unpacked
cp -f starparty.ico starparty.png win-unpacked/
rmdir win-unpacked-stage 2>/dev/null || rm -rf win-unpacked-stage
makensis installer.nsi
python3 - << 'PY'
import hashlib, pathlib
p = pathlib.Path("/agent/repos/star-party/packaging/windows/desktop/StarPartySetup.exe")
digest = hashlib.sha256(p.read_bytes()).hexdigest()
print(f"BYTES {p.stat().st_size}")
print(f"SHA256 {digest}")
PY
