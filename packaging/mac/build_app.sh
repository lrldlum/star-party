#!/bin/bash
# Build the unsigned Star Party Host.app and the zip next to it.
# Developer ID signing is a separate step (sign_and_notarize.sh) and is skipped
# when the Apple secrets are absent. This script does not sign and does not
# change system settings.
set +x
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ] || [ "$(uname -m)" != "arm64" ]; then
  echo "Star Party Host.app is built on macOS arm64 (GitHub macos-14 or an M1/M2/M3 Mac)." >&2
  exit 2
fi

ROOT=$(cd "$(dirname "$0")/../.." && pwd)
cd "$ROOT"
OUT=${STARPARTY_OUT:?set STARPARTY_OUT to the directory that should receive the .app and the zip}
mkdir -p "$OUT"

SHA=$(git rev-parse --short=12 HEAD 2>/dev/null || echo "unknown")
BUILD=$(git rev-list --count HEAD 2>/dev/null || echo "1")
VERSION=${STARPARTY_VERSION:-0.1.0}

WORK=$(mktemp -d)
cleanup() {
  rm -rf "$WORK"
}
trap cleanup EXIT

export PYTHONPATH="$ROOT${PYTHONPATH:+:$PYTHONPATH}"
echo "Downloading pinned cloudflared ${SHA}"
python3 packaging/mac/fetch_cloudflared.py --dest "$WORK/cloudflared"
chmod 755 "$WORK/cloudflared"
file "$WORK/cloudflared" | grep -q 'arm64'

export STARPARTY_CLOUDFLARED="$WORK/cloudflared"
export STARPARTY_VERSION="$VERSION"
export STARPARTY_BUILD="$BUILD"

python3 -m PyInstaller \
  --noconfirm \
  --clean \
  --distpath "$WORK/dist" \
  --workpath "$WORK/pyi" \
  packaging/mac/StarPartyHost.spec

APP="$WORK/dist/Star Party Host.app"
test -x "$APP/Contents/MacOS/StarPartyHost"
test -f packaging/mac/starparty_app.icns
mkdir -p "$APP/Contents/Resources"
cp packaging/mac/starparty_app.icns "$APP/Contents/Resources/starparty_app.icns"
# PyInstaller puts data files in Frameworks. The contract path is Resources/bin.
CF_SRC=$(find "$APP" -type f -name cloudflared -print -quit)
if [ -z "$CF_SRC" ]; then
  echo "cloudflared was not bundled" >&2
  exit 1
fi
mkdir -p "$APP/Contents/Resources/bin"
DEST="$APP/Contents/Resources/bin/cloudflared"
# PyInstaller may already expose the binary at that path through a symlink
# (Resources and Frameworks can be the same inode). macOS cp then exits 1.
if ! [ "$CF_SRC" -ef "$DEST" ]; then
  cp "$CF_SRC" "$DEST"
fi
chmod 755 "$DEST"
file "$APP/Contents/MacOS/StarPartyHost" | grep -q 'arm64'
file "$APP/Contents/Resources/bin/cloudflared" | grep -q 'arm64'
if command -v vtool >/dev/null 2>&1; then
  echo "bootloader build version:"
  vtool -show-build "$APP/Contents/MacOS/StarPartyHost" || true
fi
METALLIB=$(find "$APP" -name 'mlx.metallib' -type f -print -quit)
DYLIB=$(find "$APP" -name 'libmlx.dylib' -type f -print -quit)
if [ -z "$METALLIB" ] || [ -z "$DYLIB" ]; then
  echo "MLX metallib or libmlx.dylib was not bundled" >&2
  exit 1
fi
# The extension resolves mlx.metallib relative to its own directory.
find "$APP" -name 'core*.so' -path '*mlx*' -print | while IFS= read -r so; do
  dest="$(dirname "$so")/mlx.metallib"
  if ! [ "$METALLIB" -ef "$dest" ]; then
    cp "$METALLIB" "$dest"
  fi
done
find "$APP" -name 'libmlx.dylib' -type f -print | while IFS= read -r dylib; do
  dest="$(dirname "$dylib")/mlx.metallib"
  if ! [ "$METALLIB" -ef "$dest" ]; then
    cp "$METALLIB" "$dest"
  fi
done

# mlx/core.so links libmlx.dylib as @rpath. Point that at the copy shipped
# beside it, then ad-hoc sign again so dyld accepts the edited binaries.
# Developer ID signing, when the secrets exist, replaces this signature.
python3 packaging/mac/fix_mlx_links.py "$APP"
python3 packaging/mac/prune_app.py "$APP"
python3 packaging/mac/build_info.py --write "$APP/Contents/Resources/build_info.json" \
  --mac-signing unsigned --version "$VERSION" --git "$SHA" --arch arm64
python3 -c 'import json,sys; print("mac_signing="+json.load(open(sys.argv[1], encoding="utf-8"))["mac_signing"])' \
  "$APP/Contents/Resources/build_info.json"
codesign --force --deep --sign - "$APP"

python3 packaging/mac/info_plist.py "$APP/Contents/Info.plist" "$VERSION" "$BUILD"

STAGE="$WORK/StarPartyHost-mac-$SHA"
mkdir -p "$STAGE/app/backend" "$STAGE/bin"
cp -R "$APP" "$STAGE/Star Party Host.app"
python3 packaging/mac/build_info.py --write "$STAGE/build_info.json" \
  --mac-signing unsigned --version "$VERSION" --git "$SHA" --arch arm64
cp packaging/mac/README.md "$STAGE/README.md"
cp packaging/mac/requirements-mac.txt "$STAGE/requirements-mac.txt"
cp packaging/mac/fetch_cloudflared.py "$STAGE/fetch_cloudflared.py"
cp packaging/mac/setup.command "$STAGE/setup.command"
cp packaging/mac/start_host.command "$STAGE/start_host.command"
cp packaging/mac/start_uploader.command "$STAGE/start_uploader.command"
cp packaging/mac/stop_host.command "$STAGE/Stop Star Party Host.command"
chmod 755 "$STAGE/setup.command" "$STAGE/start_host.command" "$STAGE/start_uploader.command" "$STAGE/Stop Star Party Host.command"
printf '%s\n' "setup.command downloads the pinned cloudflared into this folder. The .app already contains its own copy." > "$STAGE/bin/README.txt"

cp -R backend/app "$STAGE/app/backend/app"
cp -R host "$STAGE/app/host"
find "$STAGE/app" -depth -type d -name '__pycache__' -exec rm -rf {} +
find "$STAGE/app" -name '*.pyc' -delete

cat > "$STAGE/VERSION.txt" << EOF
version=$VERSION
build=$BUILD
git=$SHA
cloudflared=2026.11.2
arch=arm64
backend=auto
metal=not-in-this-build
EOF

ZIP="$WORK/StarPartyHost-mac-$SHA.zip"
ditto -c -k --keepParent "$STAGE" "$ZIP"

rm -rf "$OUT/Star Party Host.app" "$OUT/StarPartyHost-mac-$SHA.zip"
cp -R "$STAGE/Star Party Host.app" "$OUT/Star Party Host.app"
cp "$ZIP" "$OUT/StarPartyHost-mac-$SHA.zip"

python3 - "$OUT/Star Party Host.app" "$OUT/StarPartyHost-mac-$SHA.zip" << 'PY'
import os
import sys

def tree_bytes(path: str) -> int:
    if os.path.isfile(path):
        return os.path.getsize(path)
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            full = os.path.join(root, name)
            if os.path.islink(full):
                continue
            try:
                total += os.path.getsize(full)
            except OSError:
                continue
    return total

app_bytes = tree_bytes(sys.argv[1])
zip_bytes = tree_bytes(sys.argv[2])
print(f"app_bytes={app_bytes}")
print(f"zip_bytes={zip_bytes}")
summary = os.environ.get("GITHUB_STEP_SUMMARY")
if summary:
    with open(summary, "a", encoding="utf-8") as handle:
        handle.write(f"- .app size: {app_bytes} bytes\n")
        handle.write(f"- zip size: {zip_bytes} bytes\n")
PY
