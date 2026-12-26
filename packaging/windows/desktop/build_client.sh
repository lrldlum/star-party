#!/bin/bash
# Client installer. No Python runtime. OutFile is StarPartySetup-Client.exe.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
cd "$HERE"

if [ ! -f starparty.ico ]; then
  echo "starparty.ico is missing" >&2
  exit 1
fi
if [ ! -d node_modules/electron ]; then
  npm install --no-audit --no-fund
fi

STAGE="$HERE/client-stage"
rm -rf "$STAGE" client-unpacked
mkdir -p "$STAGE"
cp client.js client-main.js client-preload.js preload.js calibration-picker.js shell.js runtime.js overlay.js starparty.ico starparty.png "$STAGE/"
node overlay.js "$ROOT" "$STAGE/overlay"
bash stage_calibration_deps.sh "$STAGE/overlay"
mkdir -p "$STAGE/webapp"
cp -a "$ROOT/backend/app/static/webapp/." "$STAGE/webapp/"
cat > "$STAGE/package.json" << 'EOF'
{
  "name": "starparty",
  "productName": "Star Party",
  "author": "Polaroy Technologies LLC",
  "homepage": "https://polaroytech.com",
  "main": "client-main.js"
}
EOF
npx electron-packager "$STAGE" StarParty \
  --platform=win32 \
  --arch=x64 \
  --out="$HERE/client-unpacked" \
  --overwrite \
  --asar=false \
  --executable-name=StarParty \
  --app-copyright="Copyright © 2026 Polaroy Technologies LLC. All rights reserved."
cp -f starparty.ico starparty.png "$HERE/client-unpacked/StarParty-win32-x64/"
python3 - << 'PY'
import os, pathlib
root = pathlib.Path("client-unpacked/StarParty-win32-x64")
allow = "hostname:'" + "local" + "host'"
bad = ("try" + "cloudflare",)
for path in root.rglob("*"):
    if not path.is_file() or path.stat().st_size > 8_000_000:
        continue
    data = path.read_bytes()
    text = data.decode("utf-8", "ignore")
    for needle in bad:
        if needle.encode() in data:
            raise SystemExit(f"forbidden {needle} in {path}")
    banned = "local" + "host"
    if banned in text and allow not in text:
        raise SystemExit("forbidden name in " + str(path))
print("client tree ok")
PY
makensis installer-client.nsi
python3 - << 'PY'
import hashlib, pathlib
p = pathlib.Path("StarPartySetup-Client.exe")
print(f"BYTES {p.stat().st_size}")
print(f"SHA256 {hashlib.sha256(p.read_bytes()).hexdigest()}")
PY
