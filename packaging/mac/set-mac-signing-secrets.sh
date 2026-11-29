#!/bin/bash
# Justin runs this on his Mac to store the Developer ID and App Store Connect
# API key in the private repo's Actions secrets. It prints secret names only.
set +x
set -euo pipefail

if ! command -v gh >/dev/null 2>&1 || ! gh auth status >/dev/null 2>&1; then
  echo "GitHub CLI (gh) is required and must be logged in."
  echo "1. brew install gh"
  echo "2. gh auth login"
  exit 1
fi

read -r -p "Path to the Developer ID .p12: " p12_path
read -r -s -p "Password for that .p12: " p12_password
printf '\n' >&2
read -r -p "Path to the App Store Connect API .p8: " p8_path
read -r -s -p "Key ID: " key_id
printf '\n' >&2
read -r -s -p "Issuer ID: " issuer_id
printf '\n' >&2
read -r -s -p "Team ID: " team_id
printf '\n' >&2

if [ ! -f "$p12_path" ] || [ ! -s "$p12_path" ]; then
  echo "The .p12 path is not a non-empty file." >&2
  exit 1
fi
if [ ! -f "$p8_path" ] || [ ! -s "$p8_path" ]; then
  echo "The .p8 path is not a non-empty file." >&2
  exit 1
fi
if [ -z "$p12_password" ]; then
  echo "The .p12 password was empty." >&2
  exit 1
fi
if ! printf '%s' "$key_id" | grep -Eq '^[A-Za-z0-9]{10}$'; then
  echo "Key ID must be 10 letters or digits." >&2
  exit 1
fi
if ! printf '%s' "$issuer_id" | grep -Eq '^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$'; then
  echo "Issuer ID must be a UUID." >&2
  exit 1
fi
if ! printf '%s' "$team_id" | grep -Eq '^[A-Za-z0-9]{10}$'; then
  echo "Team ID must be 10 letters or digits." >&2
  exit 1
fi

p12_b64=$(base64 < "$p12_path" | tr -d '\n\r')
p8_b64=$(base64 < "$p8_path" | tr -d '\n\r')

set_secret() {
  name=$1
  err=$(mktemp)
  if ! printf '%s' "$2" | gh secret set "$name" -R lrldlum/star-party >"$err" 2>&1; then
    rm -f "$err"
    echo "gh secret set failed for $name" >&2
    exit 1
  fi
  rm -f "$err"
  echo "$name"
}

set_secret MACOS_CERT_P12_BASE64 "$p12_b64"
set_secret MACOS_CERT_PASSWORD "$p12_password"
set_secret ASC_KEY_ID "$key_id"
set_secret ASC_ISSUER_ID "$issuer_id"
set_secret ASC_KEY_P8_BASE64 "$p8_b64"
set_secret APPLE_TEAM_ID "$team_id"

unset p12_password p12_b64 p8_b64 key_id issuer_id team_id
