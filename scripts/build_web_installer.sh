#!/bin/bash
# Build the Star Party web-installer stubs.
# Windows: StarPartyWebSetup.exe (Go, cross-compiled)
# macOS:   Star Party Setup.app (Apple Silicon bootstrapper bundle)
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ICON_DIR="${STARPARTY_ICON_DIR:-$ROOT/assets/icons}"
DIST="$ROOT/installer/dist"
WIN_SRC="$ROOT/installer/windows"
VERSION="${STARPARTY_VERSION:-1.0.3.4}"
CHANNEL="${STARPARTY_CHANNEL:-stable}"
MANIFEST_URL="${STARPARTY_MANIFEST_URL:-}"

need_icon() {
  local path="$1"
  if [ ! -f "$path" ]; then
    echo "missing icon: $path" >&2
    echo "Place the Creative Design icon pack in assets/icons/ (see assets/icons/README.md)." >&2
    exit 1
  fi
}

INSTALLER_ICO="$ICON_DIR/starparty_installer.ico"
INSTALLER_ICNS="$ICON_DIR/starparty_installer.icns"
INSTALLER_PNG="$ICON_DIR/starparty_installer_icon.png"
APP_ICO="$ICON_DIR/starparty_app.ico"
APP_ICNS="$ICON_DIR/starparty_app.icns"
APP_PNG="$ICON_DIR/starparty_app_icon.png"

# Fall back to the canonical aliases if a pack only shipped those names.
if [ ! -f "$INSTALLER_ICO" ]; then INSTALLER_ICO="$ICON_DIR/starparty.ico"; fi
if [ ! -f "$INSTALLER_ICNS" ]; then INSTALLER_ICNS="$ICON_DIR/starparty.icns"; fi
if [ ! -f "$INSTALLER_PNG" ]; then INSTALLER_PNG="$ICON_DIR/starparty_installer.png"; fi
if [ ! -f "$INSTALLER_PNG" ]; then INSTALLER_PNG="$ICON_DIR/starparty.png"; fi
if [ ! -f "$APP_ICO" ]; then APP_ICO="$ICON_DIR/starparty.ico"; fi
if [ ! -f "$APP_ICNS" ]; then APP_ICNS="$ICON_DIR/starparty.icns"; fi
if [ ! -f "$APP_PNG" ]; then APP_PNG="$ICON_DIR/starparty.png"; fi

need_icon "$INSTALLER_ICO"
need_icon "$APP_ICO"
need_icon "$INSTALLER_PNG"

if [ ! -f "$INSTALLER_ICNS" ]; then
  python3 "$ROOT/packaging/mac/desktop/make_icns.py" "$INSTALLER_PNG" "$ICON_DIR/starparty_installer.icns"
  INSTALLER_ICNS="$ICON_DIR/starparty_installer.icns"
fi
need_icon "$INSTALLER_ICNS"
if [ ! -f "$APP_ICNS" ] && [ -f "$APP_PNG" ]; then
  python3 "$ROOT/packaging/mac/desktop/make_icns.py" "$APP_PNG" "$ICON_DIR/starparty_app.icns"
  APP_ICNS="$ICON_DIR/starparty_app.icns"
fi

mkdir -p "$DIST/windows" "$DIST/macos"

# Desktop packaging copies use the app icon. The web-installer stub uses the installer icon.
cp -f "$APP_ICO" "$ROOT/packaging/windows/desktop/starparty.ico"
if [ -f "$ICON_DIR/starparty.png" ]; then
  cp -f "$ICON_DIR/starparty.png" "$ROOT/packaging/windows/desktop/starparty.png"
  cp -f "$ICON_DIR/starparty.png" "$ROOT/packaging/mac/desktop/starparty.png"
elif [ -f "$APP_PNG" ]; then
  python3 - << PY
from pathlib import Path
from PIL import Image
img = Image.open(r"$APP_PNG").convert("RGBA").resize((256, 256), Image.Resampling.LANCZOS)
img.save(r"$ROOT/packaging/windows/desktop/starparty.png")
img.save(r"$ROOT/packaging/mac/desktop/starparty.png")
PY
fi

LDFLAGS="-s -w -X main.defaultBase=${STARPARTY_DOWNLOAD_BASE:-https://app.polaroystarparty.com}"
if [ -n "$MANIFEST_URL" ]; then
  export STARPARTY_MANIFEST_URL="$MANIFEST_URL"
fi

echo "Building Windows web-installer…"
# One .syso carries both the installer icon and CompanyName/LegalCopyright.
# Linking rsrc and goversioninfo together produces two .rsrc sections.
GOVERSIONINFO="$(command -v goversioninfo || true)"
if [ -z "$GOVERSIONINFO" ] && [ -x "$(go env GOPATH)/bin/goversioninfo" ]; then
  GOVERSIONINFO="$(go env GOPATH)/bin/goversioninfo"
fi
if [ -z "$GOVERSIONINFO" ]; then
  GOBIN="$(go env GOPATH)/bin" go install github.com/josephspurrier/goversioninfo/cmd/goversioninfo@v1.4.1
  GOVERSIONINFO="$(go env GOPATH)/bin/goversioninfo"
fi
(
  cd "$WIN_SRC"
  rm -f ./*.syso
  "$GOVERSIONINFO" -64 -icon "$INSTALLER_ICO" -o versioninfo_windows_amd64.syso versioninfo.json
  GOOS=windows GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags "$LDFLAGS -H windowsgui" -o "$DIST/windows/StarPartyWebSetup.exe" .
  rm -f versioninfo_windows_amd64.syso rsrc_windows_amd64.syso
  GOOS=linux GOARCH=amd64 CGO_ENABLED=0 go build -trimpath -ldflags "$LDFLAGS" -o "$DIST/starparty-websetup" .
)
cp -f "$INSTALLER_ICO" "$DIST/windows/starparty_installer.ico"
cp -f "$INSTALLER_PNG" "$DIST/windows/starparty_installer_icon.png"
cp -f "$APP_ICO" "$DIST/windows/starparty_app.ico"

echo "Building macOS Apple Silicon setup app…"
STARPARTY_ICON_DIR="$ICON_DIR" STARPARTY_VERSION="$VERSION" bash "$ROOT/installer/macos/build_setup_app.sh" "$DIST/macos"

python3 - << PY
import hashlib
from pathlib import Path
dist = Path(r"$DIST")
lines = []
for path in [
    dist / "windows" / "StarPartyWebSetup.exe",
    dist / "starparty-websetup",
]:
    if path.is_file():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        print(f"BYTES {path.name} {path.stat().st_size}")
        print(f"SHA256 {path.name} {digest}")
        lines.append(f"{digest}  {path.name}")
(dist / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
print(f"channel={r"$CHANNEL"}")
print(f"windows={dist / 'windows' / 'StarPartyWebSetup.exe'}")
print(f"macos={dist / 'macos' / 'Star Party Setup.app'}")
PY
