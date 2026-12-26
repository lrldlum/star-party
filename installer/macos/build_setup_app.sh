#!/bin/bash
# Build "Star Party Setup.app" for Apple Silicon. Safe to run on Linux: the
# bundle is a directory tree. codesign runs only on macOS.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"
ICON_DIR="${STARPARTY_ICON_DIR:-$ROOT/assets/icons}"
OUT="${1:-$ROOT/installer/dist/macos}"
APP="$OUT/Star Party Setup.app"
VERSION="${STARPARTY_VERSION:-1.0.3.4}"

ICNS="$ICON_DIR/starparty_installer.icns"
PNG="$ICON_DIR/starparty_installer_icon.png"
if [ ! -f "$ICNS" ]; then
  ICNS="$ICON_DIR/starparty.icns"
fi
if [ ! -f "$PNG" ]; then
  PNG="$ICON_DIR/starparty_installer.png"
fi
if [ ! -f "$PNG" ]; then
  PNG="$ICON_DIR/starparty-512.png"
fi
if [ ! -f "$PNG" ]; then
  PNG="$ICON_DIR/starparty.png"
fi
if [ ! -f "$ICNS" ]; then
  if [ ! -f "$PNG" ]; then
    echo "missing icon: $ICON_DIR/starparty_installer.icns or starparty_installer_icon.png" >&2
    echo "Drop the upgraded frames-and-star pack into assets/icons/ (see assets/icons/README.md)." >&2
    exit 1
  fi
  mkdir -p "$ICON_DIR"
  python3 "$ROOT/packaging/mac/desktop/make_icns.py" "$PNG" "$ICON_DIR/starparty_installer.icns"
  ICNS="$ICON_DIR/starparty_installer.icns"
fi
if [ ! -f "$ROOT/installer/websetup.py" ]; then
  echo "missing installer/websetup.py" >&2
  exit 1
fi

rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$ICNS" "$APP/Contents/Resources/starparty_installer.icns"
cp "$ICNS" "$APP/Contents/Resources/starparty.icns"
if [ -f "$PNG" ]; then
  cp "$PNG" "$APP/Contents/Resources/starparty_installer_icon.png"
fi
if [ -f "$ICON_DIR/starparty_installer.png" ]; then
  cp "$ICON_DIR/starparty_installer.png" "$APP/Contents/Resources/starparty.png"
elif [ -f "$ICON_DIR/starparty.png" ]; then
  cp "$ICON_DIR/starparty.png" "$APP/Contents/Resources/starparty.png"
fi
if [ -f "$ICON_DIR/starparty_app.icns" ]; then
  cp "$ICON_DIR/starparty_app.icns" "$APP/Contents/Resources/starparty_app.icns"
fi
cp "$ROOT/installer/websetup.py" "$APP/Contents/Resources/websetup.py"
cp "$HERE/bootstrap.sh" "$APP/Contents/MacOS/StarPartySetup"
chmod +x "$APP/Contents/MacOS/StarPartySetup" "$APP/Contents/Resources/websetup.py"

cat > "$APP/Contents/Info.plist" << EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleDisplayName</key>
  <string>Star Party Setup</string>
  <key>CFBundleExecutable</key>
  <string>StarPartySetup</string>
  <key>CFBundleIconFile</key>
  <string>starparty_installer.icns</string>
  <key>CFBundleIdentifier</key>
  <string>com.polaroytech.starparty.setup</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>Star Party Setup</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>LSMinimumSystemVersion</key>
  <string>14.0</string>
  <key>LSArchitecturePriority</key>
  <array>
    <string>arm64</string>
  </array>
  <key>NSHighResolutionCapable</key>
  <true/>
  <key>NSHumanReadableCopyright</key>
  <string>© 2026 Polaroy Technologies LLC</string>
  <key>CFBundleGetInfoString</key>
  <string>Star Party Setup, © 2026 Polaroy Technologies LLC</string>
  <key>PolaroyPublisher</key>
  <string>Polaroy Technologies LLC</string>
  <key>PolaroyWebsite</key>
  <string>https://polaroytech.com</string>
  <key>PolaroyContact</key>
  <string>info@polaroytech.com</string>
</dict>
</plist>
EOF

# Pass default args through a small wrapper so double-click uses macos-arm64.
cat > "$APP/Contents/MacOS/StarPartySetup" << 'EOF'
#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
RES="$HERE/../Resources"
PYTHON=""
for candidate in python3 /usr/bin/python3 /opt/homebrew/bin/python3; do
  if command -v "$candidate" >/dev/null 2>&1; then
    PYTHON="$candidate"
    break
  fi
done
if [ -z "$PYTHON" ]; then
  osascript -e 'display alert "Star Party Setup" message "Python 3 is required to install Star Party." as critical' || true
  exit 1
fi
exec "$PYTHON" "$RES/websetup.py" --platform macos-arm64 "$@"
EOF
chmod +x "$APP/Contents/MacOS/StarPartySetup"

if [ "$(uname -s)" = "Darwin" ]; then
  codesign --force --deep --sign - "$APP" || true
fi

echo "app=$APP"
