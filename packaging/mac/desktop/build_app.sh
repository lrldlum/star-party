#!/bin/bash
# Build Star Party.app and StarParty-mac-<arch>.dmg.
# Run on a Mac. Apple Silicon builds arm64 natively. An Intel .app needs an
# Intel Mac, or an Apple Silicon Mac with Rosetta for the x64 Python runtime.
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

OUT="$HERE/out"
STAGE="$HERE/dist/$ARCH"
RUNTIME="$HERE/runtime-stage/$ARCH"
VERSION="${STARPARTY_VERSION:-1.0.3.4}"
BUILD="$(git -C "$ROOT" rev-list --count HEAD 2>/dev/null || echo 1)"

rm -rf "$STAGE" "$RUNTIME"
mkdir -p "$OUT" "$STAGE" "$RUNTIME"

python3 "$HERE/make_icns.py" "$HERE/starparty.png" "$HERE/starparty.icns"
python3 "$HERE/fetch_runtime.py" --arch "$ARCH" --dest "$RUNTIME"

PY="$RUNTIME/python/bin/python3"
"${RUN[@]}" "$PY" -m pip install --upgrade pip
"${RUN[@]}" "$PY" -m pip install -r "$HERE/requirements-desktop-mac.txt"

mkdir -p "$RUNTIME/app/backend"
cp -R "$ROOT/backend/app" "$RUNTIME/app/backend/app"
cp -R "$ROOT/host" "$RUNTIME/app/host"
cp "$HERE/launch_host.py" "$RUNTIME/launch_host.py"
find "$RUNTIME/app" -depth -type d -name '__pycache__' -exec rm -rf {} +
find "$RUNTIME/app" -name '*.pyc' -delete

if [ ! -d "$HERE/node_modules/electron" ]; then
  (cd "$HERE" && npm install --no-audit --no-fund)
fi

PACK_ARCH="$ARCH"
if [ "$ARCH" = "x64" ]; then PACK_ARCH="x64"; fi

(cd "$HERE" && npx electron-packager . "Star Party" \
  --platform=darwin \
  --arch="$PACK_ARCH" \
  --out="$STAGE" \
  --overwrite \
  --asar=false \
  --icon="$HERE/starparty.icns" \
  --app-bundle-id=com.polaroytech.starparty.desktop \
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
cp "$HERE/starparty.icns" "$APP/Contents/Resources/starparty.icns"
cp "$HERE/entitlements.plist" "$APP/Contents/Resources/entitlements.plist"

# Ad-hoc sign so Gatekeeper can open the unsigned alpha on the QA Mac.
codesign --force --deep --sign - "$APP" || true

DMG="$OUT/StarParty-mac-$ARCH.dmg"
rm -f "$DMG"
STAGE_DMG="$STAGE/dmg"
rm -rf "$STAGE_DMG"
mkdir -p "$STAGE_DMG"
cp -R "$APP" "$STAGE_DMG/Star Party.app"
ln -s /Applications "$STAGE_DMG/Applications"
hdiutil create -volname "Star Party" -srcfolder "$STAGE_DMG" -ov -format UDZO "$DMG"

echo "app=$APP"
echo "dmg=$DMG"
