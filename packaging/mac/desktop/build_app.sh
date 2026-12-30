#!/bin/bash
# Build Star Party.app and StarParty-mac-<arch>.dmg.
# Run on a Mac. Apple Silicon builds arm64 natively. An Intel .app needs an
# Intel Mac, or an Apple Silicon Mac with Rosetta for the x64 Python runtime.
# Stock macOS /bin/bash is 3.2, so empty arrays are expanded with the + guard.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../../.." && pwd)"
ARCH=""
UNIVERSAL=0

while [ $# -gt 0 ]; do
  case "$1" in
    --arch) ARCH="${2:-}"; shift 2 ;;
    --universal) UNIVERSAL=1; shift ;;
    *) echo "usage: build_app.sh --arch arm64|x64 | --universal" >&2; exit 2 ;;
  esac
done

if [ "$(uname -s)" != "Darwin" ]; then
  echo "build_app.sh runs on macOS. Unit tests for paths, volumes and packaging run on Linux." >&2
  exit 2
fi

if [ "$UNIVERSAL" = "1" ]; then
  bash "$0" --arch arm64
  bash "$0" --arch x64
  echo "Wrote separate arm64 and x64 apps. Python extensions are not lipo'd into one universal binary."
  exit 0
fi

if [ "$ARCH" != "arm64" ] && [ "$ARCH" != "x64" ]; then
  echo "usage: build_app.sh --arch arm64|x64 | --universal" >&2
  exit 2
fi

HOST_ARCH="$(uname -m)"
if [ "$HOST_ARCH" = "x86_64" ]; then HOST_ARCH="x64"; fi
RUN=()
if [ "$HOST_ARCH" != "$ARCH" ]; then
  if [ "$ARCH" = "x64" ] && arch -x86_64 /usr/bin/true >/dev/null 2>&1; then
    RUN=(arch -x86_64)
  else
    echo "This Mac is $HOST_ARCH. Build the $ARCH app on a matching Mac, or install Rosetta for x64." >&2
    exit 2
  fi
fi

run_py() {
  if [ "${#RUN[@]}" -gt 0 ]; then
    "${RUN[@]+"${RUN[@]}"}" "$PY" "$@"
  else
    "$PY" "$@"
  fi
}

OUT="$HERE/out"
STAGE="$HERE/dist/$ARCH"
RUNTIME="$HERE/runtime-stage/$ARCH"
VERSION="${STARPARTY_VERSION:-1.0.3.4}"
BUILD="$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)"

rm -rf "$STAGE" "$RUNTIME"
mkdir -p "$OUT" "$STAGE" "$RUNTIME"

ICON_DIR="${STARPARTY_ICON_DIR:-$ROOT/assets/icons}"
if [ -f "$ICON_DIR/starparty_app_icon.png" ]; then
  cp -f "$ICON_DIR/starparty_app_icon.png" "$HERE/starparty_app_icon.png"
  cp -f "$ICON_DIR/starparty_app_icon.png" "$HERE/starparty.png"
elif [ -f "$ICON_DIR/starparty.png" ]; then
  cp -f "$ICON_DIR/starparty.png" "$HERE/starparty.png"
fi
if [ -f "$ICON_DIR/starparty_installer_icon.png" ]; then
  cp -f "$ICON_DIR/starparty_installer_icon.png" "$HERE/starparty_installer_icon.png"
fi
if [ -f "$ICON_DIR/starparty_app.icns" ]; then
  cp -f "$ICON_DIR/starparty_app.icns" "$HERE/starparty_app.icns"
fi
if [ -f "$ICON_DIR/starparty_installer.icns" ]; then
  cp -f "$ICON_DIR/starparty_installer.icns" "$HERE/starparty_installer.icns"
fi
APP_ICNS="$HERE/starparty_app.icns"
INSTALLER_ICNS="$HERE/starparty_installer.icns"
if [ ! -f "$APP_ICNS" ]; then
  python3 "$HERE/make_icns.py" "$HERE/starparty_app_icon.png" "$APP_ICNS"
fi
if [ ! -f "$INSTALLER_ICNS" ]; then
  python3 "$HERE/make_icns.py" "$HERE/starparty_installer_icon.png" "$INSTALLER_ICNS"
fi
test -f "$APP_ICNS"
test -f "$INSTALLER_ICNS"
cp -f "$APP_ICNS" "$HERE/starparty.icns"
python3 "$HERE/fetch_runtime.py" --arch "$ARCH" --dest "$RUNTIME"
rm -f "$RUNTIME/python.tgz" "$RUNTIME/cloudflared.tgz"

PY="$RUNTIME/python/bin/python3"
run_py -m pip install --upgrade pip
run_py -m pip install -r "$HERE/requirements-desktop-mac.txt"

SITE="$RUNTIME/python/lib/python3.12/site-packages"
mkdir -p "$SITE"
# Host mode uses local files. The Windows boto3 stand-ins let storage.py import
# even before the lazy S3 path runs.
cp -R "$ROOT/packaging/windows/import_shims/." "$SITE/"

mkdir -p "$RUNTIME/app/backend"
# Ship the host and the backend package only. Tests stay out of the .app.
rsync -a --delete \
  --exclude tests --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache' \
  "$ROOT/backend/app/" "$RUNTIME/app/backend/app/"
rsync -a --delete \
  --exclude tests --exclude '__pycache__' --exclude '*.pyc' --exclude '.pytest_cache' \
  "$ROOT/host/" "$RUNTIME/app/host/"
# Guide images are read from the bundle. Do not create this folder at runtime.
mkdir -p "$RUNTIME/app/docs/images"
rsync -a "$ROOT/docs/images/" "$RUNTIME/app/docs/images/"
cp "$HERE/launch_host.py" "$RUNTIME/launch_host.py"
find "$RUNTIME" -name 'python.tgz' -delete
find "$RUNTIME" -name 'cloudflared.tgz' -delete
find "$RUNTIME" -depth -type d -name '__pycache__' -exec rm -rf {} +
find "$RUNTIME" -name '*.pyc' -delete

# Precompile before codesign so the first launch does not write .pyc into the signed bundle.
# A compile failure stops the build. Do not hide it.
PYTHONDONTWRITEBYTECODE=0 run_py -m compileall -q "$RUNTIME/app" "$RUNTIME/launch_host.py" "$SITE"

if [ ! -d "$HERE/node_modules/electron" ]; then
  (cd "$HERE" && npm install --no-audit --no-fund)
fi

rm -rf "$HERE/updater"
mkdir -p "$HERE/updater"
cp -R "$ROOT/packaging/desktop-update/." "$HERE/updater/"
rm -f "$HERE/updater/"*.test.js

rm -rf "$HERE/splash"
mkdir -p "$HERE/splash"
cp -R "$ROOT/packaging/desktop-splash/." "$HERE/splash/"
rm -f "$HERE/splash/"*.test.js

PACK_ARCH="$ARCH"

(cd "$HERE" && npx electron-packager . "Star Party" \
  --platform=darwin \
  --arch="$PACK_ARCH" \
  --out="$STAGE" \
  --overwrite \
  --asar=false \
  --icon="$APP_ICNS" \
  --app-bundle-id=com.polaroytech.starparty.desktop \
  --app-copyright="Copyright © 2026 Polaroy Technologies LLC. All rights reserved." \
  --app-version="$VERSION" \
  --build-version="$BUILD" \
  --extend-info="$HERE/extend-info.plist" \
  --ignore=node_modules \
  --ignore=out \
  --ignore=dist \
  --ignore=runtime-stage \
  --ignore='\\.test\\.js$' \
  --ignore=tests \
  --ignore=build_app \
  --ignore=README)

APP="$STAGE/Star Party-darwin-$PACK_ARCH/Star Party.app"
test -d "$APP"
python3 "$HERE/info_plist.py" "$APP/Contents/Info.plist" "$VERSION" "$BUILD"
mkdir -p "$APP/Contents/Resources"
rm -rf "$APP/Contents/Resources/runtime"
cp -R "$RUNTIME" "$APP/Contents/Resources/runtime"
rm -f "$APP/Contents/Resources/runtime/python.tgz" "$APP/Contents/Resources/runtime/cloudflared.tgz"
cp "$APP_ICNS" "$APP/Contents/Resources/starparty_app.icns"
cp "$HERE/entitlements.plist" "$APP/Contents/Resources/entitlements.plist"

# Ad-hoc sign after bytecode is written, so codesign --verify stays valid on launch.
codesign --force --deep --sign - "$APP"
codesign --verify --deep --strict "$APP"

DMG="$OUT/StarParty-mac-$ARCH.dmg"
rm -f "$DMG"
STAGE_DMG="$STAGE/dmg"
rm -rf "$STAGE_DMG"
mkdir -p "$STAGE_DMG"
cp -R "$APP" "$STAGE_DMG/Star Party.app"
ln -s /Applications "$STAGE_DMG/Applications"
RW_DMG="$STAGE/StarParty-mac-$ARCH-rw.dmg"
rm -f "$RW_DMG"
hdiutil create -volname "Star Party" -srcfolder "$STAGE_DMG" -ov -format UDRW "$RW_DMG"
ATTACH_OUT="$(hdiutil attach -readwrite -noverify -noautoopen "$RW_DMG")"
MOUNT="$(printf '%s\n' "$ATTACH_OUT" | awk -F'\t' '/\/Volumes\//{print $NF; exit}')"
test -n "$MOUNT"
test -d "$MOUNT"
cp "$INSTALLER_ICNS" "$MOUNT/.VolumeIcon.icns"
SetFile -a C "$MOUNT"
hdiutil detach "$MOUNT"
hdiutil convert "$RW_DMG" -format UDZO -ov -o "$DMG"
rm -f "$RW_DMG"

echo "app=$APP"
echo "dmg=$DMG"
