#!/bin/bash
# Sign and notarize Star Party Host.app on Justin's Mac.
# The Developer ID identity comes from the login keychain.
# Notarization uses a notarytool keychain profile. This script never
# reads or prints a password, a .p8, or a certificate.
# If no identity is found, the unsigned app and zip are left as they are.
set +x
set -euo pipefail

if [ "$(uname -s)" != "Darwin" ]; then
  echo "sign_notarize_local.sh runs on a Mac." >&2
  exit 2
fi

if [ "$#" -lt 1 ] || [ "$#" -gt 2 ]; then
  echo "usage: sign_notarize_local.sh APP [ZIP]" >&2
  exit 2
fi

APP=$1
SCRIPT_DIR=$(cd "$(dirname "$0")" && pwd)
ENT="$SCRIPT_DIR/entitlements.plist"
PROFILE=${NOTARY_KEYCHAIN_PROFILE:-starparty-notary}

if [ ! -d "$APP" ]; then
  echo "The .app was not found: $APP" >&2
  exit 2
fi

pick_identity() {
  if [ -n "${STARPARTY_SIGN_IDENTITY:-}" ]; then
    printf '%s\n' "$STARPARTY_SIGN_IDENTITY"
    return 0
  fi
  security find-identity -v -p codesigning 2>/dev/null \
    | sed -n 's/.*"\(Developer ID Application:[^"]*\)".*/\1/p' \
    | head -n 1
}

IDENTITY=$(pick_identity || true)
if [ -z "$IDENTITY" ]; then
  echo "No Developer ID Application identity in the login keychain." >&2
  echo "The unsigned app and zip are unchanged. Open Anyway still works for an unsigned copy." >&2
  echo "In Xcode: Settings > Accounts > the Polaroy team > Manage Certificates > + > Developer ID Application." >&2
  echo "Then run: security find-identity -v -p codesigning" >&2
  echo "See docs/MAC_LOCAL_BUILD.md" >&2
  exit 2
fi
echo "Signing identity found."

sign_macho() {
  codesign --force --options runtime --timestamp \
    --entitlements "$ENT" \
    --sign "$IDENTITY" \
    "$1"
}

sign_metallib() {
  codesign --force --timestamp \
    --sign "$IDENTITY" \
    "$1"
}

INFO="$APP/Contents/Resources/build_info.json"
python3 "$SCRIPT_DIR/build_info.py" --set signed "$INFO"
PARENT_INFO="$(dirname "$APP")/build_info.json"
if [ -f "$PARENT_INFO" ]; then
  python3 "$SCRIPT_DIR/build_info.py" --set signed "$PARENT_INFO"
fi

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

NOTARY_ZIP=$(mktemp -t starparty-notary).zip
cleanup() {
  rm -f "$NOTARY_ZIP"
}
trap cleanup EXIT
ditto -c -k --keepParent "$APP" "$NOTARY_ZIP"
if ! xcrun notarytool submit "$NOTARY_ZIP" --keychain-profile "$PROFILE" --wait; then
  echo "Notarization failed. The keychain profile \"$PROFILE\" may be missing." >&2
  echo "One-time setup is in docs/MAC_LOCAL_BUILD.md (notarytool store-credentials)." >&2
  echo "Do not ship this copy. mac_signing stays signed." >&2
  exit 1
fi
xcrun stapler staple "$APP"
if ! xcrun stapler validate "$APP"; then
  echo "Stapler validate failed. mac_signing stays signed." >&2
  exit 1
fi
spctl -a -vv "$APP"
codesign --verify --deep --strict "$APP"
# Leave the sealed bundle at mac_signing=signed. The parent file is a copy of
# the bundle's build_info, then marked notarized, so version and git stay current.
cp "$INFO" "$PARENT_INFO"
python3 "$SCRIPT_DIR/build_info.py" --set notarized "$PARENT_INFO"

if [ "$#" -eq 2 ]; then
  ZIP=$2
else
  GIT=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["git"])' "$INFO")
  ZIP_DIR=$(dirname "$APP")
  MATCHES=()
  while IFS= read -r found; do
    [ -n "$found" ] && MATCHES+=("$found")
  done < <(find "$ZIP_DIR" -maxdepth 1 -name "StarPartyHost-mac-${GIT}.zip" -type f -print)
  if [ "${#MATCHES[@]}" -ne 1 ]; then
    echo "Need exactly one StarPartyHost-mac-${GIT}.zip next to the app (found ${#MATCHES[@]})." >&2
    exit 1
  fi
  ZIP=${MATCHES[0]}
fi
if [ -n "${ZIP:-}" ]; then
  STAGE=$(mktemp -d)
  ditto -x -k "$ZIP" "$STAGE"
  NESTED=$(find "$STAGE" -name 'Star Party Host.app' -type d -print -quit)
  if [ -n "$NESTED" ]; then
    rm -rf "$NESTED"
    cp -R "$APP" "$NESTED"
    STAGE_INFO="$(dirname "$NESTED")/build_info.json"
    if [ -f "$STAGE_INFO" ]; then
      python3 "$SCRIPT_DIR/build_info.py" --set notarized "$STAGE_INFO"
    fi
    rm -f "$ZIP"
    ditto -c -k --keepParent "$(dirname "$NESTED")" "$ZIP"
    echo "zip=$ZIP"
  fi
  rm -rf "$STAGE"
fi

echo "mac_signing=notarized"
echo "Signed and notarized: $APP"
