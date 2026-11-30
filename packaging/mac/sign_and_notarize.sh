#!/bin/bash
# Developer ID sign and notarize Star Party Host.app.
# Secrets come from the environment (GitHub Actions). This script never echoes them.
# Notarization uses an App Store Connect API key (notarytool --key), not an Apple ID.
# No App Store, TestFlight, or Mac App Store submission.
set +x
set -euo pipefail

if [ "$#" -ne 2 ]; then
  echo "usage: sign_and_notarize.sh APP ZIP" >&2
  exit 2
fi

APP=$1
ZIP=$2
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
ENT="$SCRIPT_DIR/entitlements.plist"

dry_run() {
  # Placeholders only. Do not expand secret variables in this function.
  echo "codesign --force --options runtime --timestamp --entitlements ${ENT} --sign \"Developer ID Application: <redacted>\" <inner-so-dylib-under ${APP}>"
  echo "codesign --force --timestamp --sign \"Developer ID Application: <redacted>\" <inner-metallib-under ${APP}>"
  echo "codesign --force --options runtime --timestamp --entitlements ${ENT} --sign \"Developer ID Application: <redacted>\" ${APP}"
  echo "ditto -c -k --keepParent ${APP} ${ZIP}"
  echo "xcrun notarytool submit ${ZIP} --key <redacted.p8> --key-id <redacted> --issuer <redacted> --wait"
  echo "xcrun stapler staple ${APP}"
  echo "spctl --assess --type execute -vv ${APP}"
  echo "ditto -c -k --keepParent ${APP} ${ZIP}"
}

if [ "${SIGN_DRY_RUN:-}" = "1" ]; then
  dry_run
  exit 0
fi

missing=""
if [ -z "${MACOS_CERT_P12_BASE64:-}" ]; then missing="$missing MACOS_CERT_P12_BASE64"; fi
if [ -z "${MACOS_CERT_PASSWORD:-}" ]; then missing="$missing MACOS_CERT_PASSWORD"; fi
if [ -z "${ASC_KEY_ID:-}" ]; then missing="$missing ASC_KEY_ID"; fi
if [ -z "${ASC_ISSUER_ID:-}" ]; then missing="$missing ASC_ISSUER_ID"; fi
if [ -z "${ASC_KEY_P8_BASE64:-}" ]; then missing="$missing ASC_KEY_P8_BASE64"; fi
if [ -z "${APPLE_TEAM_ID:-}" ]; then missing="$missing APPLE_TEAM_ID"; fi
if [ -n "$missing" ]; then
  echo "Signing skipped: no Apple secrets configured (alpha is unsigned)"
  echo "Missing secret names:$missing"
  exit 0
fi

if [ ! -d "$APP" ]; then
  echo "Signing failed: the .app was not found." >&2
  exit 1
fi

WORKDIR=$(mktemp -d)
chmod 700 "$WORKDIR"
P8_FILE="$WORKDIR/AuthKey.p8"
P12_FILE="$WORKDIR/cert.p12"
PEM_FILE="$WORKDIR/identity.pem"
KEYCHAIN="$WORKDIR/sign.keychain-db"
KC_PASS=$(openssl rand -base64 32 | tr -d '\n\r')
PREV_FILE="$WORKDIR/keychains.txt"

cleanup() {
  status=$?
  rm -f "$P8_FILE" "$P12_FILE" "$PEM_FILE"
  if [ -n "${KEYCHAIN:-}" ]; then
    security delete-keychain "$KEYCHAIN" >/dev/null 2>&1 || true
  fi
  if [ -f "$PREV_FILE" ]; then
    # Restore the previous search list. Paths are keychain files, not secrets.
    # shellcheck disable=SC2046
    security list-keychains -d user -s $(sed 's/^[[:space:]]*//;s/"//g' "$PREV_FILE") >/dev/null 2>&1 || true
  fi
  rm -rf "$WORKDIR"
  exit "$status"
}
trap cleanup EXIT

if ! printf '%s' "$MACOS_CERT_P12_BASE64" | tr -d ' \t\n\r' | base64 -D > "$P12_FILE" 2>/dev/null; then
  echo "Signing failed: the certificate secret is not valid base64." >&2
  exit 1
fi
if ! printf '%s' "$ASC_KEY_P8_BASE64" | tr -d ' \t\n\r' | base64 -D > "$P8_FILE" 2>/dev/null; then
  echo "Signing failed: the API key secret is not valid base64." >&2
  exit 1
fi
chmod 600 "$P8_FILE" "$P12_FILE"

security list-keychains -d user > "$PREV_FILE"
if ! security create-keychain -p "$KC_PASS" "$KEYCHAIN" >/dev/null 2>&1; then
  echo "Signing failed: could not create a temporary keychain." >&2
  exit 1
fi
security set-keychain-settings -lut 21600 "$KEYCHAIN" >/dev/null
security unlock-keychain -p "$KC_PASS" "$KEYCHAIN" >/dev/null
security list-keychains -d user -s "$KEYCHAIN" $(sed 's/^[[:space:]]*//;s/"//g' "$PREV_FILE") >/dev/null
# The p12 password stays in the environment. It is not a command-line argument.
if ! openssl pkcs12 -in "$P12_FILE" -passin env:MACOS_CERT_PASSWORD -nodes -out "$PEM_FILE" >/dev/null 2>&1; then
  echo "Signing failed: could not read the Developer ID certificate." >&2
  exit 1
fi
chmod 600 "$PEM_FILE"
if ! security import "$PEM_FILE" -k "$KEYCHAIN" -T /usr/bin/codesign -T /usr/bin/security >/dev/null 2>&1; then
  echo "Signing failed: could not import the Developer ID certificate." >&2
  exit 1
fi
security set-key-partition-list -S apple-tool:,apple:,codesign: -s -k "$KC_PASS" "$KEYCHAIN" >/dev/null

IDENTITY=$(security find-identity -v -p codesigning "$KEYCHAIN" | sed -n 's/.*"\(Developer ID Application:[^"]*\)".*/\1/p' | head -n 1)
if [ -z "$IDENTITY" ]; then
  echo "Signing failed: no Developer ID Application identity in the temporary keychain." >&2
  exit 1
fi
case "$IDENTITY" in
  *"$APPLE_TEAM_ID"*) ;;
  *)
    echo "Signing failed: the Developer ID identity does not include APPLE_TEAM_ID." >&2
    exit 1
    ;;
esac

sign_macho() {
  codesign --force --options runtime --timestamp \
    --entitlements "$ENT" \
    --sign "$IDENTITY" \
    "$1"
}

# A metallib is not an executable. Sign it, without the hardened-runtime entitlement set.
sign_metallib() {
  codesign --force --timestamp \
    --sign "$IDENTITY" \
    "$1"
}

# Seal mac_signing=signed before codesign. Do not modify the bundle after this.
# The parent file, outside the .app, becomes notarized only after notarytool
# and stapler validate both succeed.
python3 "$SCRIPT_DIR/build_info.py" --set signed "$APP/Contents/Resources/build_info.json"
PARENT_INFO="$(dirname "$APP")/build_info.json"
if [ -f "$PARENT_INFO" ]; then
  python3 "$SCRIPT_DIR/build_info.py" --set signed "$PARENT_INFO"
fi

# Inside-out: deepest path first, then the app bundle. .so and .dylib are Mach-O.
# .metallib is signed in the same pass so it is sealed before its parent.
find "$APP" -type f -print | awk '{ print length($0) "\t" $0 }' | sort -nr | cut -f 2- | while IFS= read -r target; do
  case "$target" in
    *.metallib)
      sign_metallib "$target" || exit 1
      ;;
    *)
      if file "$target" | grep -q 'Mach-O'; then
        sign_macho "$target" || exit 1
      fi
      ;;
  esac
done
sign_macho "$APP"

rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
xcrun notarytool submit "$ZIP" --key "$P8_FILE" --key-id "$ASC_KEY_ID" --issuer "$ASC_ISSUER_ID" --wait
xcrun stapler staple "$APP"
xcrun stapler validate "$APP"
spctl --assess --type execute -vv "$APP"
# The bundle was sealed as signed. notarized lives only in the parent file,
# outside the .app, so the signature stays intact.
if [ ! -f "$PARENT_INFO" ]; then
  cp "$APP/Contents/Resources/build_info.json" "$PARENT_INFO"
fi
python3 "$SCRIPT_DIR/build_info.py" --set notarized "$PARENT_INFO"
rm -f "$ZIP"
ditto -c -k --keepParent "$APP" "$ZIP"
echo "Signing and notarization finished."
