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

# Stage the host overlay from this checkout. Do not commit packaging/windows/desktop/overlay.
OVERLAY="$HERE/overlay"
rm -rf "$OVERLAY"
node overlay.js "$ROOT" "$OVERLAY"
# Windows wheels for the SMB stack the 60bb9dd package did not pin. They land in
# the existing embeddable Python. Config and frames are not in this tree.
python3 -m pip install --target "$OVERLAY/python/Lib/site-packages" \
  --platform win_amd64 --python-version 312 --implementation cp --only-binary=:all: \
  --upgrade --no-compile 'sspilib>=0.5.0' 'smbprotocol==1.17.0'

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
  --ignore=build_client \
  --ignore=/main\\.js$ \
  --ignore=client-preload\\.js \
  --ignore=\\.test\\.js$ \
  --ignore=shot_fixture \
  --ignore=runtime\\.test\\.js
mv win-unpacked-stage/StarParty-win32-x64 win-unpacked
cp -f starparty.ico starparty.png win-unpacked/
rmdir win-unpacked-stage 2>/dev/null || rm -rf win-unpacked-stage
makensis installer.nsi
python3 - << PY
import hashlib, pathlib
here = pathlib.Path(r"$HERE")
p = here / "StarPartySetup.exe"
digest = hashlib.sha256(p.read_bytes()).hexdigest()
(here / "SHA256SUMS.txt").write_text(f"{digest}  StarPartySetup.exe\n", encoding="utf-8")
print(f"BYTES {p.stat().st_size}")
print(f"SHA256 {digest}")
PY
