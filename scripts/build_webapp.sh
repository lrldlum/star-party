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
# Same server pointers as the iPhone app (eas.json "preview" env): the baked API URL + the stable config file the app
# re-reads when a tunnel moves. The Mac launcher overrides the default at runtime (window.__STARPARTY_MAC_LAUNCHER__);
# the FastAPI-hosted copy ignores both (same-origin). No EXPO_PUBLIC_SMB_BRIDGE: only the launcher has a bridge.
eval "$(node -e '
  const env = (require("./eas.json").build?.preview?.env) || {};
  for (const k of ["EXPO_PUBLIC_API_URL", "EXPO_PUBLIC_CONFIG_URL"]) {
    const v = String(env[k] || "");
    if (/^https:\/\/[A-Za-z0-9.\/_-]+$/.test(v)) console.log(`export ${k}=${JSON.stringify(v)}`);
  }
')"
unset EXPO_PUBLIC_SMB_BRIDGE
echo "web export: API=${EXPO_PUBLIC_API_URL:-unset} CONFIG=${EXPO_PUBLIC_CONFIG_URL:-unset}"
npx expo export --platform web --output-dir "$TMP/export" --clear
test -f "$TMP/export/index.html"
python3 - "$TMP/export/index.html" << 'PY'
import pathlib, sys
path = pathlib.Path(sys.argv[1])
html = path.read_text(encoding="utf-8")
boot = (
    "<script>try{var n=localStorage.getItem('sp-night');var h=new Date().getHours();"
    "if(n==='1'||(n!=='0'&&(h>=18||h<6)))document.documentElement.classList.add('night');}"
    "catch(e){}</script>"
)
if "sp-night" not in html and "</head>" in html:
    html = html.replace("</head>", boot + "</head>", 1)
    path.write_text(html, encoding="utf-8")
PY
rm -rf "$DEST.new"
cp -a "$TMP/export" "$DEST.new"
rm -f "$DEST.new/metadata.json"
rm -rf "$DEST.old"
if [ -d "$DEST" ]; then mv "$DEST" "$DEST.old"; fi
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
echo "web app installed in $DEST ($(du -sh "$DEST" | cut -f1))"
