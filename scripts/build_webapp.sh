#!/usr/bin/env bash
# Unified web: export the v5 Expo app for web and install it where FastAPI serves it (backend/app/static/webapp).
# Exports into a temp dir first, then swaps it in, so a failed export never leaves a half-written app behind.
# (No folder named dist/build/out: the export lives in the backend's static tree.)
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DEST="$ROOT/backend/app/static/webapp"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/starparty-webapp.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
cd "$ROOT/mobile"
npx expo export --platform web --output-dir "$TMP/export" --clear
test -f "$TMP/export/index.html"
rm -rf "$DEST.new"
cp -a "$TMP/export" "$DEST.new"
rm -f "$DEST.new/metadata.json"
rm -rf "$DEST.old"
if [ -d "$DEST" ]; then mv "$DEST" "$DEST.old"; fi
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
echo "web app installed in $DEST ($(du -sh "$DEST" | cut -f1))"
