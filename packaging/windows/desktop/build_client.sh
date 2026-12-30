#!/bin/bash
# Client installer. No Python runtime. OutFile is StarPartySetup-Client.exe.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
cd "$HERE"

ICON_DIR="${STARPARTY_ICON_DIR:-$ROOT/assets/icons}"
if [ -f "$ICON_DIR/starparty_app.ico" ]; then
  cp -f "$ICON_DIR/starparty_app.ico" starparty_app.ico
  cp -f "$ICON_DIR/starparty_app.ico" starparty.ico
fi
if [ -f "$ICON_DIR/starparty_app_icon.png" ]; then
  cp -f "$ICON_DIR/starparty_app_icon.png" starparty_app_icon.png
  cp -f "$ICON_DIR/starparty_app_icon.png" starparty.png
elif [ -f "$ICON_DIR/starparty.png" ]; then
  cp -f "$ICON_DIR/starparty.png" starparty.png
fi
if [ -f "$ICON_DIR/starparty_installer.ico" ]; then
  cp -f "$ICON_DIR/starparty_installer.ico" starparty_installer.ico
fi
if [ -f "$ICON_DIR/starparty_installer_icon.png" ]; then
  cp -f "$ICON_DIR/starparty_installer_icon.png" starparty_installer_icon.png
fi
for icon in starparty_app.ico starparty_app_icon.png starparty_installer.ico starparty_installer_icon.png; do
  if [ ! -f "$icon" ]; then
    echo "$icon is missing" >&2
    exit 1
  fi
done
if [ ! -d node_modules/electron ]; then
  npm install --no-audit --no-fund
fi

STAGE="$HERE/client-stage"
rm -rf "$STAGE" client-unpacked
mkdir -p "$STAGE"
cp client.js client-main.js client-preload.js preload.js calibration-picker.js shell.js runtime.js overlay.js updater-load.js splash-load.js starting.html starparty_app.ico starparty_app_icon.png starparty.ico starparty.png "$STAGE/"
mkdir -p "$STAGE/splash"
cp -R "$ROOT/packaging/desktop-splash/." "$STAGE/splash/"
rm -f "$STAGE/splash/"*.test.js
mkdir -p "$STAGE/updater"
cp -R "$ROOT/packaging/desktop-update/." "$STAGE/updater/"
rm -f "$STAGE/updater/"*.test.js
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
node set_exe_icon.js "$HERE/client-unpacked/StarParty-win32-x64/StarParty.exe" starparty_app.ico
cp -f starparty_app.ico starparty_app_icon.png starparty.ico starparty.png "$HERE/client-unpacked/StarParty-win32-x64/"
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
