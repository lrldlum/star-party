#!/bin/bash
# Build StarPartySetup.exe on Linux. The Python/CUDA runtime is not inside it.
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

# Stage the host overlay from this checkout. Do not commit packaging/windows/desktop/overlay.
OVERLAY="$HERE/overlay"
rm -rf "$OVERLAY"
node overlay.js "$ROOT" "$OVERLAY"
bash stage_calibration_deps.sh "$OVERLAY"
git -C "$ROOT" rev-parse HEAD > "$OVERLAY/VERSION.txt"
# sspilib only. smbprotocol, cryptography and pyspnego stay at the versions
# already in the TUF package. --no-deps keeps this from upgrading them.
python3 -m pip install --target "$OVERLAY/python/Lib/site-packages" \
  --platform win_amd64 --python-version 312 --implementation cp --only-binary=:all: \
  --no-deps --no-compile 'sspilib==0.6.0'
rm -rf "$OVERLAY/python/Lib/site-packages/bin" "$OVERLAY/python/Lib/site-packages"/__pycache__

if [ ! -d node_modules/electron ]; then
  npm install --no-audit --no-fund
fi
rm -rf updater
mkdir -p updater
cp -R "$ROOT/packaging/desktop-update/." updater/
rm -f updater/*.test.js
rm -rf splash
mkdir -p splash
cp -R "$ROOT/packaging/desktop-splash/." splash/
rm -f splash/*.test.js
rm -rf win-unpacked-stage win-unpacked
# Do not pass --icon: electron-packager's rcedit needs Wine on Linux.
npx electron-packager . StarParty \
  --platform=win32 \
  --arch=x64 \
  --out=win-unpacked-stage \
  --overwrite \
  --asar=false \
  --executable-name=StarParty \
  --app-copyright="Copyright © 2026 Polaroy Technologies LLC. All rights reserved." \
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
  --ignore=installer-client\\.nsi \
  --ignore=set_exe_icon\\.js \
  --ignore=starparty_installer \
  --ignore=\\.gitignore$ \
  --ignore=SHA256SUMS \
  --ignore=runtime\\.test\\.js
mv win-unpacked-stage/StarParty-win32-x64 win-unpacked
node set_exe_icon.js win-unpacked/StarParty.exe starparty_app.ico
cp -f starparty_app.ico starparty_app_icon.png starparty.ico starparty.png win-unpacked/
python3 - << PY
import hashlib
from pathlib import Path
here = Path(r"$HERE")
app = here / "win-unpacked" / "StarParty.exe"
digest = hashlib.sha256(app.read_bytes()).hexdigest()
target = here / "win-unpacked" / "resources" / "app" / "SHA256SUMS.txt"
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(f"{digest}  StarParty.exe\n", encoding="utf-8")
print(f"INAPP SHA256 StarParty.exe {digest}")
PY
rmdir win-unpacked-stage 2>/dev/null || rm -rf win-unpacked-stage
makensis installer.nsi
python3 - << PY
import hashlib, pathlib
here = pathlib.Path(r"$HERE")
setup = here / "StarPartySetup.exe"
app = here / "win-unpacked" / "StarParty.exe"
lines = []
for path in (setup, app):
    if not path.is_file():
        continue
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    lines.append(f"{digest}  {path.name}")
    print(f"BYTES {path.name} {path.stat().st_size}")
    print(f"SHA256 {path.name} {digest}")
(here / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
